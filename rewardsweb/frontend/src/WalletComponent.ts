import { BaseWallet, WalletManager } from "@txnlab/use-wallet";
import {
  makePaymentTxnWithSuggestedParamsFromObject,
  encodeUnsignedTransaction,
  isValidAddress,
} from "algosdk";
import { newBinding } from "./binding";
import { uint8ArrayToBase64 } from "./walletAdapters";

/**
 * Component for managing individual wallet connections and interactions.
 * 
 * Handles the UI and logic for connecting/disconnecting wallets, setting
 * active accounts and signing in. Each wallet instance gets its own
 * WalletComponent. A card may leave out controls it does not need: the admin
 * pages render cards without the sign-in button.
 * 
 * @example
 * ```typescript
 * const walletComponent = new WalletComponent(wallet, walletManager)
 * walletComponent.bind(document.getElementById('wallet-pera'))
 * ```
 */
export class WalletComponent {
  /** The wallet instance this component manages */
  wallet: BaseWallet;
  /** The wallet manager for broader wallet state management */
  manager: WalletManager;
  private unsubscribe?: () => void;
  private element: HTMLElement | null = null;

  /**
   * Creates an instance of WalletComponent.
   *
   * @param wallet - The wallet instance to manage
   * @param manager - The wallet manager for broader state management
   */
  constructor(wallet: BaseWallet, manager: WalletManager) {
    this.wallet = wallet;
    this.manager = manager;
    this.unsubscribe = wallet.subscribe(() => {
      this.render(this.wallet as any);
    });
  }

  /**
   * Binds the component to a DOM element and initializes event listeners.
   *
   * @param element - The HTML element to bind the component to
   */
  bind(element: HTMLElement) {
    this.element = element;
    this.addEventListeners();
    this.render(this.wallet as any);
  }

  /**
   * Renders the current wallet state to the UI.
   *
   * Updates button visibility, active status badges, and account dropdown
   * based on the wallet's connection and active state.
   *
   * @param state - The current wallet state
   * @private
   */
  private render(state: { isConnected: boolean, isActive: boolean, accounts: any[], activeAccount: any }) {
    /* istanbul ignore next */
    if (!this.element) return;

    const { isConnected, isActive, accounts, activeAccount } = state;

    const connectBtn = this.element.querySelector<HTMLButtonElement>(`#connect-button-${this.wallet.id}`);
    const disconnectBtn = this.element.querySelector<HTMLButtonElement>(`#disconnect-button-${this.wallet.id}`);
    const setActiveBtn = this.element.querySelector<HTMLButtonElement>(`#set-active-button-${this.wallet.id}`);
    const authBtn = this.element.querySelector<HTMLButtonElement>(`#auth-button-${this.wallet.id}`);
    const accountSelect = this.element.querySelector<HTMLSelectElement>('select');
    const nameHeader = this.element.querySelector<HTMLHeadingElement>('h4');

    if (connectBtn) connectBtn.style.display = isConnected ? 'none' : 'block';
    if (disconnectBtn) disconnectBtn.style.display = isConnected ? 'block' : 'none';
    if (setActiveBtn) setActiveBtn.style.display = isConnected && !isActive ? 'block' : 'none';
    if (authBtn) authBtn.style.display = isConnected && isActive ? 'block' : 'none';

    if (nameHeader) {
      let activeBadge = nameHeader.querySelector('.badge');
      if (isActive && !activeBadge) {
        activeBadge = document.createElement('span');
        activeBadge.className = 'badge badge-success ml-2';
        activeBadge.textContent = 'Active';
        nameHeader.appendChild(activeBadge);
      } else if (!isActive && activeBadge) {
        activeBadge.remove();
      }
    }

    if (accountSelect) {
      accountSelect.innerHTML = '';
      if (isConnected && accounts.length > 0) {
        accounts.forEach(account => {
          const option = document.createElement('option');
          option.value = account.address;
          option.textContent = `${account.address.substring(0, 6)}...${account.address.substring(account.address.length - 6)}`;
          option.selected = account.address === activeAccount?.address;
          accountSelect.appendChild(option);
        });
      } else {
        const option = document.createElement('option');
        option.textContent = 'No accounts';
        option.disabled = true;
        accountSelect.appendChild(option);
      }
    }
  }

  /**
   * Connects the wallet.
   *
   * Initiates the wallet connection process.
   */
  connect = async () => {
    await this.wallet?.connect();
  };

  /**
   * Disconnects the wallet.
   *
   * Terminates the wallet connection and clears session data.
   */
  disconnect = async () => {
    await this.wallet?.disconnect();
  };

  /**
   * Sets this wallet as the active wallet.
   *
   * Makes this wallet the primary wallet for transactions and operations.
   */
  setActive = async () => {
    await this.wallet?.setActive();
  };

  /**
   * Authenticates the user with the backend using wallet signing.
   *
   * Performs a cryptographic authentication flow:
   * 1. Fetches a nonce from the backend
   * 2. Signs the nonce with the wallet
   * 3. Verifies the signature with the backend
   * 4. Redirects on successful authentication
   */
  auth = async (nextUrl?: string) => {
    try {
      const activeAddress = this.wallet?.activeAccount?.address;
      if (!activeAddress || !isValidAddress(activeAddress)) {
        throw new Error(
          `Invalid or missing address: ${activeAddress || "undefined"}`
        );
      }

      const getCsrfToken = () => {
        const name = "csrftoken";
        const cookieValue =
          document.cookie
            .match("(^|;)\\s*" + name + "\\s*=\\s*([^;]+)")
            ?.pop() || "";
        return (
          cookieValue ||
          (
            document.querySelector(
              'input[name="csrfmiddlewaretoken"]'
            ) as HTMLInputElement
          )?.value ||
          ""
        );
      };
      const headers = {
        "Content-Type": "application/json",
        "X-CSRFToken": getCsrfToken(),
      };

      // Secret only this page knows; the verify refuses the proof without it.
      const binding = newBinding();
      const nonceResponse = await fetch("/api/wallet/nonce/", {
        method: "POST",
        headers,
        body: JSON.stringify({ address: activeAddress, binding }),
      });
      const nonceData = await nonceResponse.json();
      if (nonceData.error) {
        throw new Error(`Failed to fetch nonce: ${nonceData.error}`);
      }
      const nonce = nonceData.nonce;
      const prefix = nonceData.prefix;

      const message = `${prefix}${nonce}`;
      const note = new TextEncoder().encode(message);
      const suggestedParams = await this.manager.algodClient
        .getTransactionParams()
        .do();
      const transaction = makePaymentTxnWithSuggestedParamsFromObject({
        sender: activeAddress,
        receiver: activeAddress,
        amount: 0,
        note,
        suggestedParams,
      });
      const encodedTx = encodeUnsignedTransaction(transaction);
      const signedTxs = await this.wallet.signTransactions([encodedTx]);

      if (!signedTxs[0]) {
        throw new Error("No signed transaction returned");
      }
      const signedTxBytes = signedTxs[0];
      const signedTxBase64 = uint8ArrayToBase64(signedTxBytes);

      const body: {
        address: string;
        signedTransaction: string;
        nonce: string;
        binding: string;
        next?: string;
      } = {
        address: activeAddress,
        signedTransaction: signedTxBase64,
        nonce,
        binding,
      };

      if (nextUrl) {
        body.next = nextUrl;
      }

      const verifyResponse = await fetch("/api/wallet/verify/", {
        method: "POST",
        headers,
        body: JSON.stringify(body),
      });
      const verifyData = await verifyResponse.json();
      if (!verifyData.success) {
        throw new Error(`Verification failed: ${verifyData.error}`);
      }

      /* istanbul ignore next */
      window.location.href = verifyData.redirect_url || "/"; 

    } catch (error: unknown) {
      /* istanbul ignore next */
      const errorMessage = error instanceof Error ? error.message : String(error); 
      console.error("[App] Error signing data:", error);
      if (this.element) {
        const errorDiv = document.createElement("div");
        errorDiv.className = "alert alert-error mt-4";
        errorDiv.textContent = errorMessage;
        this.element.appendChild(errorDiv);
        setTimeout(() => errorDiv.remove(), 5000);
      }
    }
  };

  /**
   * Sets the active account for the wallet.
   *
   * @param event - The change event from the account selection dropdown
   */
  setActiveAccount = async (event: Event) => {
    const target = event.target as HTMLSelectElement;
    await this.wallet?.setActiveAccount(target.value);
  };

  /**
   * Adds event listeners for user interactions.
   *
   * Handles clicks on connection buttons and changes to account selection.
   *
   * @private
   */
  addEventListeners() {
    /* istanbul ignore next */
    if (!this.element) return;

    this.element.addEventListener("click", async (e: Event) => {
      const target = e.target as HTMLElement;
      if (target.id === `connect-button-${this.wallet.id}`) {
        await this.connect();
      } else if (target.id === `disconnect-button-${this.wallet.id}`) {
        await this.disconnect();
      } else if (target.id === `set-active-button-${this.wallet.id}`) {
        await this.setActive();
      } else if (target.id === `auth-button-${this.wallet.id}`) {
        const nextUrl = target.dataset.nextUrl;
        await this.auth(nextUrl);
      }
    });

    this.element.addEventListener("change", async (e: Event) => {
      const target = e.target as HTMLElement;
      if (target.tagName.toLowerCase() === "select") {
        await this.setActiveAccount(e);
      }
    });
  }

  /**
   * Cleans up the component by removing event listeners and subscriptions.
   *
   * Should be called when the component is no longer needed to prevent
   * memory leaks and unwanted behavior.
   */
  destroy() {
    if (this.unsubscribe) {
      this.unsubscribe();
    }
    if (this.element) {
      try {
        this.element.removeEventListener("click", this.addEventListeners as EventListener);
        this.element.removeEventListener("change", this.addEventListeners as EventListener);
      } catch (error) {
        console.debug(
          "[WalletComponent] Error during event listener cleanup:",
          error
        );
      }
    }
  }
}
