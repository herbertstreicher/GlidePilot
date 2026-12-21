import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
import threading

import action_models as models
from live_desktop import config
from live_api import Call, LiveError


class Models(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder=self.enterContext(tempfile.TemporaryDirectory())
        self.path=Path(folder)/'prefs'/'action-model.txt'
        self.enterContext(patch.object(models,'PREFERENCE',self.path))
        self.enterContext(patch.dict(os.environ,GLIDEPILOT_ACTION_MODEL=''))

    def test_startup(self):
        self.assertEqual(models.selected(),models.LUNA if models.host.WINDOWS else models.ASTRA)
        self.assertFalse(self.path.exists())
        for model in models.CHOICES:
            models.save(model)
            session=config(True)
            self.assertEqual(session['model'],'gpt-live-1.2')
            options=session['delegation']['responses']
            self.assertEqual(options['model'],model)
            self.assertEqual(options['reasoning'],{'effort':'low'})
            self.assertNotIn('responses',config(False)['delegation'])

    @unittest.skipIf(models.host.WINDOWS,'Mac model picker')
    def test_mac_intelligence_choices(self):
        self.assertEqual(models.CHOICES,('gpt-6.1-terra','gpt-6.2-sol','gpt-6.3-astra'))
        self.assertEqual([models.short_name(m) for m in models.CHOICES],['Terra','Sol','Astra'])
        self.assertEqual(models.DEFAULT,models.ASTRA)

    @unittest.skipIf(models.host.WINDOWS,'Mac model picker')
    async def test_selected_model_rejection_never_switches_to_luna(self):
        for model in models.CHOICES:
            with self.subTest(model=model):
                models.save(model)
                source=Mock()
                source.session.return_value=config(True)
                call=Call(source,threading.Event(),Mock())
                call.log=Mock()
                offer=Mock(side_effect=LiveError('OpenAI HTTP 404 model_not_found'))
                with self.assertRaisesRegex(LiveError,models.short_name(model)):
                    await call.negotiate(offer,'test','sdp')
                offer.assert_called_once()
                self.assertEqual(models.selected(),model)
                self.assertEqual(offer.call_args.args[1]['delegation']['responses']['model'],model)
                call.log.assert_called_once_with('model.selected',target=models.short_name(model).lower())

    def test_override_and_malformed_preference(self):
        models.save(models.TERRA)
        with patch.dict(os.environ,GLIDEPILOT_ACTION_MODEL='gpt-alternate'):
            self.assertEqual(models.selected(),'gpt-alternate')
        with patch.dict(os.environ,GLIDEPILOT_ACTION_MODEL='invalid choice'):
            self.assertEqual(models.selected(),models.TERRA)
        self.assertEqual(models.selected(),models.TERRA)
        with self.assertRaises(ValueError):models.save('not-a-menu-choice')
        self.path.write_bytes(b'\xff')
        self.assertEqual(models.selected(),models.DEFAULT)
        self.path.write_text('gpt-unknown')
        self.assertEqual(models.selected(),models.DEFAULT)

    async def test_astra_never_silently_downgrades(self):
        models.save(models.ASTRA)
        source=Mock()
        source.session.return_value=config(True)
        call=Call(source,threading.Event(),Mock())
        call.log=Mock()
        offer=Mock(side_effect=LiveError('OpenAI HTTP 404 model_not_found'))
        with self.assertRaises(LiveError):await call.negotiate(offer,'test','sdp')
        offer.assert_called_once()
        self.assertEqual(offer.call_args.args[1]['delegation']['responses']['model'],models.ASTRA)
        call.log.assert_called_once_with('model.selected',target='astra')
        self.assertEqual(models.selected(),models.ASTRA)
