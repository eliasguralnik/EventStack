import os
import unittest
from unittest.mock import patch

import eventstack as es
from eventstack import stage
from eventstack.env import stage as env_stage
from eventstack.testing import expect


class StageTests(unittest.TestCase):
    def setUp(self) -> None:
        stage.reset()

    def tearDown(self) -> None:
        stage.reset()

    def test_default_stages_and_default_active_prod(self) -> None:
        clean_env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("STAGE", "EVENTSTACK_STAGE", "_EVENTSTACK_DEV", "_EVENTSTACK_TEST")
        }
        with patch.dict(os.environ, clean_env, clear=True):
            expect(stage.known).equal(frozenset({"dev", "staging", "prod", "test"}))
            expect(stage.get()).equal(frozenset({"prod"}))
            expect(stage.has("prod")).is_true()
            expect(stage.has("dev")).is_false()
            expect("prod" in stage).is_true()

    def test_create_set_unset_and_unset_all(self) -> None:
        stage.create("qa")
        stage.create("mqtt_debug")

        expect(stage.has("qa")).is_false()

        stage.set("dev")
        expect(stage.get()).equal(frozenset({"dev"}))

        stage.set("qa", "mqtt_debug")
        expect(stage.get()).equal(frozenset({"dev", "qa", "mqtt_debug"}))
        expect(stage.has("qa")).is_true()
        expect(stage.has("staging", "qa")).is_true()

        stage.unset("mqtt_debug")
        expect(stage.get()).equal(frozenset({"dev", "qa"}))
        expect(stage.has("mqtt_debug")).is_false()

        stage.unset_all()
        expect(stage.get()).equal(frozenset())
        expect(stage.has("dev")).is_false()

    def test_unknown_stage_raises_clear_error(self) -> None:
        with expect.raises(ValueError, "Unknown stage 'dve'"):
            stage.set("dve")

        with expect.raises(ValueError, "Unknown stage 'dve'"):
            stage.has("dve")

        with expect.raises(ValueError, "Unknown stage 'dve'"):
            stage.unset("dve")

    def test_env_and_cli_auto_detection(self) -> None:
        with patch.dict(os.environ, {"_EVENTSTACK_DEV": "1"}, clear=False):
            os.environ.pop("STAGE", None)
            os.environ.pop("EVENTSTACK_STAGE", None)
            os.environ.pop("_EVENTSTACK_TEST", None)
            expect(stage.get()).equal(frozenset({"dev"}))

        with patch.dict(os.environ, {"_EVENTSTACK_TEST": "1"}, clear=False):
            os.environ.pop("STAGE", None)
            os.environ.pop("EVENTSTACK_STAGE", None)
            expect(stage.get()).equal(frozenset({"test"}))

        stage.create("qa")
        with patch.dict(os.environ, {"STAGE": "staging, qa"}, clear=False):
            os.environ.pop("EVENTSTACK_STAGE", None)
            expect(stage.get()).equal(frozenset({"staging", "qa"}))

    def test_eventstack_env_import_and_callable_env_coexist(self) -> None:
        expect(env_stage is stage).is_true()
        binding = es.env("PORT", default=1883)
        expect(binding.name).equal("PORT")
        expect(binding.default).equal(1883)

    def test_stage_constants_and_dynamic_attributes(self) -> None:
        expect(stage.DEV).equal("dev")
        expect(stage.STAGING).equal("staging")
        expect(stage.PROD).equal("prod")
        expect(stage.TEST).equal("test")

        qa = stage.create("qa")
        expect(qa).equal("qa")
        expect(stage.QA).equal("qa")

        a, b = stage.create("canary", "mqtt_debug")
        expect((a, b)).equal(("canary", "mqtt_debug"))
        expect(stage.MQTT_DEBUG).equal("mqtt_debug")

        stage.set(stage.DEV, stage.QA)
        expect(stage.has(stage.QA)).is_true()

        with expect.raises(AttributeError, "Unknown stage attribute: stage.DVE"):
            _ = stage.DVE
