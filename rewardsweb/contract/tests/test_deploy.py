"""Testing module for :py:mod:`contract.deploy` module."""

from pathlib import Path
from unittest import mock

import contract.deploy
from contract.deploy import (
    delete_dapp,
    deploy_and_setup,
    deploy_app,
    setup_app,
)


class TestContractDeployFunctions:
    """Testing class for :py:mod:`contract.deploy` functions."""

    # # delete_dapp
    def test_contract_deploy_delete_dapp_calls_delete_app(self, mocker):
        network = "testnet"
        app_id = 5052

        env = {
            "algod_token_testnet": "token",
            "algod_address_testnet": "address",
            "admin_testnet_mnemonic": "mnemonic",
        }

        mocked_env = mocker.patch(
            "contract.deploy.environment_variables", return_value=env
        )

        client = mocker.MagicMock()
        mocked_client = mocker.patch("contract.deploy.AlgodClient", return_value=client)

        creator_private_key = mocker.MagicMock()
        mocked_private_key = mocker.patch(
            "contract.deploy.private_key_from_mnemonic",
            return_value=creator_private_key,
        )

        mocked_delete = mocker.patch("contract.deploy.delete_app")

        delete_dapp(network, app_id)

        mocked_env.assert_called_once_with()
        mocked_client.assert_called_once_with("token", "address")
        mocked_private_key.assert_called_once_with("mnemonic")
        mocked_delete.assert_called_once_with(client, creator_private_key, app_id)

    def test_contract_deploy_delete_dapp_for_mainnet(self, mocker):
        network = "mainnet"
        app_id = 5058

        env = {
            "algod_token_mainnet": "TOKEN_MAIN",
            "algod_address_mainnet": "ADDRESS_MAIN",
            "admin_mainnet_mnemonic": "MNEMONIC_MAIN",
        }

        mocker.patch("contract.deploy.environment_variables", return_value=env)

        client = mocker.MagicMock()
        mocker.patch("contract.deploy.AlgodClient", return_value=client)

        creator_private_key = mocker.MagicMock()
        mocker.patch(
            "contract.deploy.private_key_from_mnemonic",
            return_value=creator_private_key,
        )

        mocked_delete = mocker.patch("contract.deploy.delete_app")

        delete_dapp(network, app_id)

        mocked_delete.assert_called_once_with(client, creator_private_key, app_id)

    # # deploy_app
    def test_contract_deploy_deploy_app_for_provided_network(self, mocker):
        algod_token, algod_address, creator_mnemonic = (
            mocker.MagicMock(),
            mocker.MagicMock(),
            mocker.MagicMock(),
        )
        dapp_name = "Rewards"
        env = {
            "algod_token_mainnet": algod_token,
            "algod_address_mainnet": algod_address,
            "admin_mainnet_mnemonic": creator_mnemonic,
            "algod_token_testnet": mocker.MagicMock(),
            "algod_address_testnet": mocker.MagicMock(),
            "admin_testnet_mnemonic": mocker.MagicMock(),
            "rewards_dapp_name": dapp_name,
        }
        mocked_env = mocker.patch(
            "contract.deploy.environment_variables", return_value=env
        )
        client = mocker.MagicMock()
        mocked_client = mocker.patch("contract.deploy.AlgodClient", return_value=client)
        creator_private_key = mocker.MagicMock()
        mocked_private_key = mocker.patch(
            "contract.deploy.private_key_from_mnemonic",
            return_value=creator_private_key,
        )
        contract_json = {"contract": "json"}
        mocked_json = mocker.patch(
            "contract.deploy.read_json", return_value=contract_json
        )
        approval_program, clear_program = mocker.MagicMock(), mocker.MagicMock()
        mocked_compile = mocker.patch(
            "contract.deploy.compile_program",
            side_effect=[approval_program, clear_program],
        )
        app_id = 5050
        genesis_hash = "SGO1GKSzyE7IEPItTxCByw9x8FmnrCDexi9/cOUJOiI="
        mocked_create = mocker.patch(
            "contract.deploy.create_app", return_value=(app_id, genesis_hash)
        )
        approval_source, clear_source, json_file = (
            mocker.MagicMock(),
            mocker.MagicMock(),
            mocker.MagicMock(),
        )
        contract_json_path = (
            Path(contract.deploy.__file__).resolve().parent
            / "artifacts"
            / f"{dapp_name}.arc56.json"
        )
        with mock.patch(
            "contract.deploy.open",
            side_effect=[approval_source, clear_source, json_file],
        ) as mocked_open, mock.patch("contract.deploy.json.dump") as mocked_dump:
            returned = deploy_app(network="mainnet")
            assert returned == app_id
            calls = [
                mocker.call(
                    Path(contract.deploy.__file__).resolve().parent
                    / "artifacts"
                    / f"{dapp_name}.approval.teal"
                ),
                mocker.call(
                    Path(contract.deploy.__file__).resolve().parent
                    / "artifacts"
                    / f"{dapp_name}.clear.teal"
                ),
                mocker.call(contract_json_path, "w"),
            ]
            mocked_open.assert_has_calls(calls, any_order=True)
            assert mocked_open.call_count == 3
            mocked_dump.assert_called_once_with(
                contract_json, json_file.__enter__.return_value, indent=4
            )
            approval_source.read.assert_called_once_with()
            approval_source.read.return_value.encode.assert_called_once_with()
            clear_source.read.assert_called_once_with()
            clear_source.read.return_value.encode.assert_called_once_with()
        mocked_env.assert_called_once_with()
        mocked_client.assert_called_once_with(algod_token, algod_address)
        mocked_private_key.assert_called_once_with(creator_mnemonic)
        mocked_json.assert_called_once_with(contract_json_path)
        calls = [
            mocker.call(client, approval_source.read.return_value.encode.return_value),
            mocker.call(client, clear_source.read.return_value.encode.return_value),
        ]
        mocked_compile.assert_has_calls(calls, any_order=True)
        assert mocked_compile.call_count == 2
        mocked_create.assert_called_once_with(
            client, creator_private_key, approval_program, clear_program, contract_json
        )

    def test_contract_deploy_deploy_app_functionality(self, mocker):
        algod_token, algod_address, creator_mnemonic = (
            mocker.MagicMock(),
            mocker.MagicMock(),
            mocker.MagicMock(),
        )
        dapp_name = "Rewards"
        env = {
            "algod_token_testnet": mocker.MagicMock(),
            "algod_address_testnet": mocker.MagicMock(),
            "admin_testnet_mnemonic": mocker.MagicMock(),
            "algod_token_mainnet": algod_token,
            "algod_address_mainnet": algod_address,
            "admin_mainnet_mnemonic": creator_mnemonic,
            "rewards_dapp_name": dapp_name,
        }
        mocked_env = mocker.patch(
            "contract.deploy.environment_variables", return_value=env
        )
        client = mocker.MagicMock()
        mocked_client = mocker.patch("contract.deploy.AlgodClient", return_value=client)
        creator_private_key = mocker.MagicMock()
        mocked_private_key = mocker.patch(
            "contract.deploy.private_key_from_mnemonic",
            return_value=creator_private_key,
        )
        contract_json = {"contract": "json", "networks": {"foo": "bar"}}
        mocked_json = mocker.patch(
            "contract.deploy.read_json", return_value=contract_json
        )
        approval_program, clear_program = mocker.MagicMock(), mocker.MagicMock()
        mocked_compile = mocker.patch(
            "contract.deploy.compile_program",
            side_effect=[approval_program, clear_program],
        )
        app_id = 5050
        genesis_hash = "SGO1GKSzyE7IEPItTxCByw9x8FmnrCDexi9/cOUJOiI="
        mocked_create = mocker.patch(
            "contract.deploy.create_app", return_value=(app_id, genesis_hash)
        )
        approval_source, clear_source, json_file = (
            mocker.MagicMock(),
            mocker.MagicMock(),
            mocker.MagicMock(),
        )
        contract_json_path = (
            Path(contract.deploy.__file__).resolve().parent
            / "artifacts"
            / f"{dapp_name}.arc56.json"
        )
        with mock.patch(
            "contract.deploy.open",
            side_effect=[approval_source, clear_source, json_file],
        ) as mocked_open, mock.patch("contract.deploy.json.dump") as mocked_dump:
            returned = deploy_app()
            assert returned == app_id
            assert (
                "SGO1GKSzyE7IEPItTxCByw9x8FmnrCDexi9/cOUJOiI="
                in contract_json["networks"]
            )
            assert contract_json["networks"][
                "SGO1GKSzyE7IEPItTxCByw9x8FmnrCDexi9/cOUJOiI="
            ] == {"appID": 5050}
            calls = [
                mocker.call(
                    Path(contract.deploy.__file__).resolve().parent
                    / "artifacts"
                    / f"{dapp_name}.approval.teal"
                ),
                mocker.call(
                    Path(contract.deploy.__file__).resolve().parent
                    / "artifacts"
                    / f"{dapp_name}.clear.teal"
                ),
                mocker.call(contract_json_path, "w"),
            ]
            mocked_open.assert_has_calls(calls, any_order=True)
            assert mocked_open.call_count == 3
            mocked_dump.assert_called_once_with(
                contract_json, json_file.__enter__.return_value, indent=4
            )
            approval_source.read.assert_called_once_with()
            approval_source.read.return_value.encode.assert_called_once_with()
            clear_source.read.assert_called_once_with()
            clear_source.read.return_value.encode.assert_called_once_with()
        mocked_env.assert_called_once_with()
        mocked_client.assert_called_once_with(algod_token, algod_address)
        mocked_private_key.assert_called_once_with(creator_mnemonic)
        mocked_json.assert_called_once_with(contract_json_path)
        calls = [
            mocker.call(client, approval_source.read.return_value.encode.return_value),
            mocker.call(client, clear_source.read.return_value.encode.return_value),
        ]
        mocked_compile.assert_has_calls(calls, any_order=True)
        assert mocked_compile.call_count == 2
        mocked_create.assert_called_once_with(
            client, creator_private_key, approval_program, clear_program, contract_json
        )

    # # setup_app
    def test_contract_deploy_setup_app_uses_default_network(self, mocker):
        env = {
            "algod_token_testnet": "token_test",
            "algod_address_testnet": "address_test",
            "rewards_token_id_testnet": 502,
            "claim_period_duration": 3600,
        }
        mocked_env = mocker.patch(
            "contract.deploy.environment_variables", return_value=env
        )
        client = mocker.MagicMock()
        genesis_hash = mocker.MagicMock()
        client.suggested_params.return_value.gh = genesis_hash
        mocked_client = mocker.patch("contract.deploy.AlgodClient", return_value=client)
        app_id = 5050
        sp = mocker.MagicMock()
        atc_method_stub = {
            "sender": "SENDER",
            "signer": "SIGNER",
            "contract": mocker.MagicMock(),
            "sp": sp,
            "app_id": app_id,
        }
        mocked_atc_stub = mocker.patch(
            "contract.deploy.atc_method_stub", return_value=atc_method_stub
        )
        atc = mocker.MagicMock()
        mocked_atc = mocker.patch(
            "contract.deploy.AtomicTransactionComposer", return_value=atc
        )
        mocker.patch("builtins.print")
        setup_app("testnet")
        mocked_env.assert_called_once_with()
        mocked_client.assert_called_once_with("token_test", "address_test")
        mocked_atc_stub.assert_called_once_with(client, "testnet")
        mocked_atc.assert_called_once_with()
        atc.add_method_call.assert_called_once_with(
            app_id=app_id,
            method=atc_method_stub["contract"].get_method_by_name.return_value,
            sender=atc_method_stub["sender"],
            sp=sp,
            signer=atc_method_stub["signer"],
            method_args=[502, 3600],
            foreign_assets=[502],
        )
        atc.execute.assert_called_once_with(client, 2)

    def test_contract_deploy_setup_app_for_provided_network(self, mocker):
        env = {
            "algod_token_mainnet": "mainnet_token",
            "algod_address_mainnet": "mainnet_address",
            "rewards_token_id_mainnet": 503,
            "claim_period_duration": 7200,
        }
        mocked_env = mocker.patch(
            "contract.deploy.environment_variables", return_value=env
        )
        client = mocker.MagicMock()
        genesis_hash = mocker.MagicMock()
        client.suggested_params.return_value.gh = genesis_hash
        mocked_client = mocker.patch("contract.deploy.AlgodClient", return_value=client)
        app_id = 5050
        sp = mocker.MagicMock()
        atc_method_stub = {
            "sender": "SENDER",
            "signer": "SIGNER",
            "contract": mocker.MagicMock(),
            "sp": sp,
            "app_id": app_id,
        }
        mocked_atc_stub = mocker.patch(
            "contract.deploy.atc_method_stub", return_value=atc_method_stub
        )
        atc = mocker.MagicMock()
        mocked_atc = mocker.patch(
            "contract.deploy.AtomicTransactionComposer", return_value=atc
        )
        mocker.patch("builtins.print")
        setup_app("mainnet")
        mocked_env.assert_called_once_with()
        mocked_client.assert_called_once_with("mainnet_token", "mainnet_address")
        mocked_atc_stub.assert_called_once_with(client, "mainnet")
        mocked_atc.assert_called_once_with()
        atc.add_method_call.assert_called_once_with(
            app_id=app_id,
            method=atc_method_stub["contract"].get_method_by_name.return_value,
            sender=atc_method_stub["sender"],
            sp=sp,
            signer=atc_method_stub["signer"],
            method_args=[503, 7200],
            foreign_assets=[503],
        )
        atc.execute.assert_called_once_with(client, 2)

    # # deploy_and_setup
    def test_contract_deploy_deploy_and_setup_functionality(self, mocker):
        app_id = 5052
        mocked_deploy = mocker.patch("contract.deploy.deploy_app", return_value=app_id)
        mocked_fund = mocker.patch("contract.deploy.fund_app")
        mocked_setup = mocker.patch("contract.deploy.setup_app")
        returned = deploy_and_setup("mainnet")
        mocked_deploy.assert_called_once_with("mainnet")
        mocked_fund.assert_called_once_with(app_id, "mainnet", amount=500_000)
        mocked_setup.assert_called_once_with("mainnet")
        assert returned == app_id
