"""Replay the routing hazards of the Mac session with fake windows, AX and data channel."""
import asyncio
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import sys

import action_sequence
from diagnostics import Journal
from live_desktop import config
import test_action_sequence
from test_action_sequence import step,key,click


@unittest.skipIf(sys.platform=='win32','Mac-specific input')
class ChatTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        fixture=self.fixture=test_action_sequence.Sequence()
        fixture.setUp()
        self.s,self.v,self.d=fixture.s,fixture.v,fixture.d
        self.v.sim.owner[100]='ChatGPT'
        self.d.foreground.return_value=(100,'ChatGPT')
        self.ax=ax=self.d.ax
        self.d.running.runningApplicationWithProcessIdentifier_.side_effect=None
        self.d.running.runningApplicationWithProcessIdentifier_.return_value.bundleIdentifier.return_value='com.openai.codex'
        self.d.running.runningApplicationWithProcessIdentifier_.return_value.localizedName.return_value='ChatGPT'
        self.map={
            ('app',100):dict(AXFocusedWindow='win',AXFocusedUIElement='composer'),
            'win':dict(AXRole='AXWindow',AXTitle='GlidePilot — Codex',AXDocument='thread:1',
                       AXChildren=['composer','send']),
            'composer':dict(AXWindow='win',AXRole='AXTextArea',AXValue='',AXDescription='Message'),
            'send':dict(AXRole='AXButton',AXTitle='Send message',AXEnabled=True),
            'echo':dict(AXRole='AXStaticText',AXValue=''),
        }
        self.boxes={'win':self.v.sim.rows[21],'composer':(-740,510,400,90),
                    'send':(-330,530,30,30),'echo':(-680,400,280,30)}
        self.enterContext(patch('window_index.rect',side_effect=self.box))
        self.enterContext(patch('chat_route.rect',side_effect=self.box))
        self.enterContext(patch('chat_editor.rect',side_effect=self.box))
        self.enterContext(patch('accessible_controls.rect',side_effect=self.box))
        self.secure=self.enterContext(patch('visual_entry.secure_input',return_value=False))
        ax.AXUIElementCopyAttributeValue.side_effect=self.attr
        ax.AXUIElementCopyElementAtPosition.side_effect=lambda _,x,y,out:(0,'send' if x>=-340 else 'composer')
        ax.AXUIElementIsAttributeSettable.return_value=(0,True)
        ax.AXUIElementSetAttributeValue.side_effect=self.write
        ax.AXUIElementPerformAction.side_effect=self.press
        self.run_plan=fixture.run_plan
        self.text='A message about the local journal.'
        self.check=step('chat_check','@1','GlidePilot')
        self.draft=step('chat_draft','@1',self.text)
        self.send=step('chat_send','@1')

    def box(self,ax,node):return self.boxes.get(node,())
    def attr(self,node,k,out):return (0,self.map.get(node,{}).get(k))
    def write(self,node,key,value):
        self.map[node]['AXValue']=value
        return 0
    def press(self,node,action):
        self.assertEqual((node,action),('send','AXPress'))
        self.map['echo']['AXValue']=self.map['composer']['AXValue']
        self.map['win']['AXChildren'].append('echo')
        self.map['composer']['AXValue']=''
        return 0

    async def bind(self):
        await self.v.step('observe')
        data=await self.run_plan(self.check)
        self.assertEqual(data['status'],'verified',data)
    async def prepare(self):
        await self.bind()
        data=await self.run_plan(self.draft)
        self.assertEqual(data['status'],'verified',data)
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_reply_preview_stays_read_only_and_pinned(self):
        from test_quick_decisions import choice
        from quick_decisions import Route
        chat=self
        await chat.prepare()
        await chat.run_plan(chat.send)
        s=chat.s
        s.quick=Route()
        for name,count in [('GlidePilot — Codex',2),('Kite',1)]:
            chat.map['win']['AXTitle']=name
            s.quick.heard('new',s.input_turn,False)
            s.quick.receive(choice('latest_reply'),s.input_turn)
            data=await chat.run_plan(step('observe'))
            raw=chat.v.c.channel.send.call_args_list[-2].args[0]
            self.assertLessEqual(len(raw),60000)
            self.assertEqual(raw.count('input_image'),count,data)
            self.assertIsNone(s.view.crop)
        self.assertEqual(chat.ax.AXUIElementPerformAction.call_count,1)

    async def test_fast_prepare_preserves_separate_send(self):
        await self.v.step('observe')
        before=self.s.screen.get.call_count
        data=await self.run_plan(self.check,self.draft)
        self.assertEqual(data['status'],'verified',data)
        self.assertEqual(self.s.screen.get.call_count-before,1)
        self.ax.AXUIElementSetAttributeValue.assert_called_once_with('composer','AXSelectedText',self.text)
        self.ax.AXUIElementPerformAction.assert_not_called()
        self.assertEqual((await self.run_plan(self.send))['status'],'verified')

    async def next_request(self):
        self.s.input_activity(time.monotonic()+4)
        self.s.delegated()
        await self.v.step('observe')

    async def live_test_then_request(self):
        self.test_text='A short rehearsal draft.'
        self.text='Add the folding diagram to the handout and keep the written instructions.'
        self.draft=step('chat_draft','@1',self.text)
        self.map['win']['AXTitle']='Paper crafts · Fold a blue kite'
        self.check=step('chat_check','@1',self.map['win']['AXTitle'])
        self.map['composer']['AXValue']='GlidePilot test'
        self.s.approve=unittest.mock.Mock(return_value=True)
        await self.v.step('observe')
        result=await self.run_plan(self.check,step('chat_draft','@1',self.test_text))
        self.assertEqual(result['status'],'verified',result)
        self.s.approve.assert_called_once()
        self.s.approve.reset_mock()
        self.assertIn('draft only',(await self.run_plan(step('finish_task',text='Test complete')))['result'])
        await self.next_request()

    async def test_new_request_after_test_cleared(self):
        await self.live_test_then_request()
        self.map['composer']['AXValue']=''
        data=await self.run_plan(self.check,self.draft)
        self.assertEqual(data['status'],'verified',data)
        self.s.approve.assert_not_called()
        self.assertEqual(self.map['composer']['AXValue'],self.text)
        self.ax.AXUIElementPerformAction.assert_not_called()
        sent=await self.run_plan(self.send)
        self.assertIn('outgoing message visible',sent['result'])
        self.assertEqual(self.map['echo']['AXValue'],self.text)
        self.assertEqual(self.map['composer']['AXValue'],'')
        self.ax.AXUIElementPerformAction.assert_called_once()

    async def test_new_request_after_test_still_present(self):
        await self.live_test_then_request()
        result=await self.run_plan(self.check,self.draft)
        self.assertEqual(result['status'],'verified',result)
        self.s.approve.assert_called_once()
        self.assertEqual(self.map['composer']['AXValue'],self.text)
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_new_request_preserves_user_question_mark(self):
        await self.live_test_then_request()
        self.map['composer']['AXValue']='?'
        self.s.approve.return_value=False
        data=await self.run_plan(self.check,self.draft)
        self.assertIn('declined',data['result'])
        self.s.approve.assert_called_once()
        self.assertEqual(self.map['composer']['AXValue'],'?')
        self.assertEqual((await self.run_plan(self.send))['status'],'blocked')
        self.ax.AXUIElementSetAttributeValue.assert_called_once()
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_new_request_cannot_send_old_test_on_decline(self):
        await self.live_test_then_request()
        self.s.approve.return_value=False
        self.assertEqual((await self.run_plan(self.check,self.draft))['status'],'blocked')
        self.assertEqual((await self.run_plan(self.check))['status'],'verified')
        self.assertEqual((await self.run_plan(self.send))['status'],'blocked')
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_distinct_text_same_turn_is_not_a_new_request(self):
        await self.prepare()
        self.s.approve=unittest.mock.Mock(return_value=True)
        self.assertEqual((await self.run_plan(self.check,step('chat_draft','@1','Other')))['status'],'blocked')
        self.s.approve.assert_not_called()
        self.ax.AXUIElementSetAttributeValue.assert_called_once()
        self.assertEqual((await self.run_plan(self.send))['status'],'blocked')
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_same_text_next_turn_only_reverifies_never_retypes(self):
        await self.prepare()
        await self.next_request()
        self.assertEqual((await self.run_plan(self.check,self.draft))['status'],'verified')
        self.ax.AXUIElementSetAttributeValue.assert_called_once()
        self.ax.AXUIElementPerformAction.assert_not_called()
        self.assertEqual((await self.run_plan(self.send))['status'],'verified')

    async def test_missing_same_text_next_turn_does_not_replay(self):
        await self.prepare()
        self.map['composer']['AXValue']=''
        await self.next_request()
        self.assertEqual((await self.run_plan(self.check,self.draft))['status'],'blocked')
        self.ax.AXUIElementSetAttributeValue.assert_called_once()
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_uncertain_write_stays_locked_across_requests(self):
        await self.bind()
        self.ax.AXUIElementSetAttributeValue.side_effect=lambda *_:0
        self.assertEqual((await self.run_plan(self.draft))['status'],'blocked')
        await self.next_request()
        self.s.approve=unittest.mock.Mock(return_value=True)
        for text in (self.text,'Different text'):
            self.assertEqual((await self.run_plan(self.check,step('chat_draft','@1',text)))['status'],'blocked')
        self.s.approve.assert_not_called()
        self.ax.AXUIElementSetAttributeValue.assert_called_once()
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_rejected_replacement_not_prompted_again(self):
        await self.live_test_then_request()
        self.s.approve.return_value=False
        for _ in range(2):
            self.assertEqual((await self.run_plan(self.check,self.draft))['status'],'blocked')
        self.s.approve.assert_called_once()
        self.assertEqual(self.map['composer']['AXValue'],self.test_text)

    async def test_named_check_alone_never_rearms_old_send(self):
        await self.live_test_then_request()
        self.assertEqual((await self.run_plan(self.check))['status'],'verified')
        self.assertEqual((await self.run_plan(self.send))['status'],'blocked')
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_delayed_previous_receipt_cannot_verify_a_new_draft(self):
        await self.prepare()
        self.ax.AXUIElementPerformAction.side_effect=lambda *_:1
        self.assertEqual((await self.run_plan(self.send))['status'],'blocked')
        self.press('send','AXPress')
        await self.next_request()
        result=await self.run_plan(self.check,step('chat_draft','@1','New request'))
        self.assertEqual(result['status'],'blocked',result)
        self.assertIn('previous outgoing',result['result'])
        self.ax.AXUIElementSetAttributeValue.assert_called_once()
        self.ax.AXUIElementPerformAction.assert_called_once()

    async def test_fast_prepare_wrong_thread_never_writes(self):
        await self.v.step('observe')
        self.map['win']['AXTitle']='Kite'
        data=await self.run_plan(self.check,self.draft)
        self.assertEqual(data['status'],'blocked')
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_message_transaction_and_fresh_reply(self):
        await self.prepare()
        result=await self.run_plan(self.send)
        self.assertEqual(result['status'],'verified',result)
        self.assertIn('outgoing message visible',result['result'])
        self.assertNotIn(self.text,str(result))
        self.assertIsNotNone(self.s.view.crop)
        self.assertEqual(self.ax.AXUIElementSetAttributeValue.call_count,1)
        self.d.execute.assert_not_called()
        self.assertFalse(self.v.posts)
        before=self.s.screen.get.call_count
        status=await self.run_plan(step('chat_check','@1'))
        self.assertEqual(status['status'],'observed',status)
        self.assertGreater(self.s.screen.get.call_count,before)
        self.assertIn('input_image',str(self.v.c.channel.send.call_args_list[-2]))
        self.assertEqual((await self.run_plan(self.send))['status'],'blocked')
        self.assertEqual(self.ax.AXUIElementPerformAction.call_count,1)

    def suggestion(self,**attrs):
        self.map['composer'].update(dict(AXValue='Suggestion',AXSelectedTextRange='range',**attrs))
        self.ax.AXValueGetValue.side_effect=lambda *args:(True,(0,0))
        self.s.approve=unittest.mock.Mock(return_value=False)

    async def test_unclassified_codex_suggestion_only_inserts(self):
        self.suggestion()
        await self.prepare()
        self.s.approve.assert_not_called()
        self.ax.AXUIElementSetAttributeValue.assert_called_once_with('composer','AXSelectedText',self.text)

    async def test_counted_hint_only_inserts(self):
        self.suggestion(AXPlaceholderValue='Suggestion',AXNumberOfCharacters=10)
        await self.prepare()
        self.s.approve.assert_not_called()
        self.ax.AXUIElementSetAttributeValue.assert_called_once_with('composer','AXSelectedText',self.text)

    async def test_range_reports_only_structure(self):
        self.suggestion(AXNumberOfCharacters=1)
        self.ax.AXUIElementCopyParameterizedAttributeValue.return_value=(0,'\n')
        await self.prepare()
        self.s.approve.assert_not_called()

    async def test_confirmed_content_at_start_needs_approval(self):
        self.suggestion(AXNumberOfCharacters=10)
        self.ax.AXUIElementCopyParameterizedAttributeValue.return_value=(0,'Suggestion')
        await self.bind()
        self.assertEqual((await self.run_plan(self.draft))['status'],'blocked')
        self.s.approve.assert_called_once()
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_range_proves_content_without_count(self):
        self.suggestion()
        self.ax.AXUIElementCopyParameterizedAttributeValue.return_value=(0,'Suggestion')
        await self.bind()
        self.assertEqual((await self.run_plan(self.draft))['status'],'blocked')
        self.s.approve.assert_called_once()
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_selection_appears_before_insertion(self):
        self.suggestion()
        def select(*args):
            self.map['composer']['AXSelectedText']='S'
            return (0,True)
        self.ax.AXUIElementIsAttributeSettable.side_effect=select
        await self.bind()
        self.assertEqual((await self.run_plan(self.draft))['status'],'blocked')
        self.ax.AXUIElementSetAttributeValue.assert_not_called()
        self.d.q.CGEventPostToPid.assert_not_called()

    async def test_insertion_did_not_dismiss_suggestion(self):
        self.suggestion()
        self.ax.AXUIElementSetAttributeValue.side_effect=lambda node,key,text:self.write(node,key,text+'Suggestion')
        await self.bind()
        for action in (self.draft,self.draft,self.send):
            self.assertEqual((await self.run_plan(action))['status'],'blocked')
        self.ax.AXUIElementSetAttributeValue.assert_called_once_with('composer','AXSelectedText',self.text)
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_readonly_hint_pid_insert_checks_each_caret(self):
        self.suggestion()
        self.ax.AXUIElementIsAttributeSettable.return_value=(0,False)
        q=self.d.q
        q.CGEventCreateKeyboardEvent.side_effect=lambda _,code,down:dict(down=down)
        q.CGEventKeyboardSetUnicodeString.side_effect=lambda event,size,text:event.update(text=text)
        written=''
        def post(pid,event):
            nonlocal written
            self.assertEqual(pid,100)
            if event['down']:
                written+=event['text']
                self.map['composer']['AXValue']=written
        self.ax.AXValueGetValue.side_effect=lambda *args:(True,(len(written),0))
        q.CGEventPostToPid.side_effect=post
        await self.prepare()
        self.assertEqual(written,self.text)
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_suggestion_is_not_a_draft(self):
        self.map['composer'].update(AXValue='Can you help?',AXPlaceholderValue='Can you help?',AXNumberOfCharacters=0)
        self.s.approve=unittest.mock.Mock(return_value=False)
        await self.prepare()
        self.s.approve.assert_not_called()
        self.ax.AXUIElementSetAttributeValue.assert_called_once_with('composer','AXSelectedText',self.text)

    async def test_restored_suggestion_after_sending(self):
        await self.prepare()
        def press(*args):
            self.press(*args)
            self.map['composer'].update(AXValue='Ask anything',AXPlaceholderValue='Ask anything',AXNumberOfCharacters=0)
            return 0
        self.ax.AXUIElementPerformAction.side_effect=press
        self.assertEqual((await self.run_plan(self.send))['status'],'verified')

    async def test_empty_rich_structural_marker(self):
        self.map['composer'].update(AXValue='\n',AXNumberOfCharacters=0)
        await self.prepare()

    async def test_authoritative_empty_count_and_caret(self):
        self.map['composer'].update(AXValue='Can',AXNumberOfCharacters=0,AXSelectedTextRange='range')
        self.ax.AXValueGetValue.side_effect=lambda *args:(True,(0,0))
        def write(node,key,text):
            self.map[node]['AXNumberOfCharacters']=len(text)
            return self.write(node,key,text)
        self.ax.AXUIElementSetAttributeValue.side_effect=write
        await self.prepare()

    async def test_matching_hint_but_real_editable_content(self):
        self.map['composer'].update(AXValue='Can',AXPlaceholderValue='Can',AXNumberOfCharacters=3)
        await self.bind()
        self.assertEqual((await self.run_plan(self.draft))['status'],'blocked')
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_declined_replacement_no_input(self):
        self.map['composer']['AXValue']='Can'
        self.s.approve=lambda *_:False
        await self.bind()
        self.assertIn('declined',(await self.run_plan(self.draft))['result'])
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_local_one_shot_replacement(self):
        self.map['composer']['AXValue']='Can'
        self.s.approve=unittest.mock.Mock(return_value=True)
        await self.prepare()
        self.s.approve.assert_called_once()
        self.ax.AXUIElementSetAttributeValue.assert_called_once_with('composer','AXValue',self.text)
        self.assertEqual((await self.run_plan(self.draft))['status'],'blocked')
        self.s.approve.assert_called_once()
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_approved_replacement_read_only_value(self):
        self.map['composer']['AXValue']='Can'
        self.s.approve=lambda *_:True
        self.ax.AXUIElementIsAttributeSettable.side_effect=lambda _,key,out:(0,key=='AXSelectedTextRange')
        self.ax.AXValueCreate.side_effect=lambda _,span:span
        def select(node,key,span):
            self.assertEqual((node,key,span),('composer','AXSelectedTextRange',(0,3)))
            self.map[node]['AXSelectedText']='Can'
            return 0
        self.ax.AXUIElementSetAttributeValue.side_effect=select
        q=self.d.q
        q.CGEventCreateKeyboardEvent.side_effect=lambda _,code,down:dict(down=down)
        q.CGEventKeyboardSetUnicodeString.side_effect=lambda event,size,text:event.update(text=text)
        def post(pid,event):
            if event['down']:
                field=self.map['composer']
                field['AXValue']=('' if field.pop('AXSelectedText','') else field['AXValue'])+event['text']
        q.CGEventPostToPid.side_effect=post
        await self.prepare()
        self.assertEqual(self.map['composer']['AXValue'],self.text)
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_changed_draft_after_review(self):
        self.map['composer']['AXValue']='Can'
        def change(*args):
            self.map['composer']['AXValue']='New draft'
            return True
        self.s.approve=change
        await self.bind()
        self.assertEqual((await self.run_plan(self.draft))['status'],'blocked')
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_switched_thread_during_review(self):
        self.map['composer']['AXValue']='Can'
        def change(*args):
            self.map['win']['AXTitle']='Another thread'
            return True
        self.s.approve=change
        await self.bind()
        self.assertEqual((await self.run_plan(self.draft))['status'],'blocked')
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_separator_hint_preserves_exact_identity(self):
        self.map['win']['AXTitle']='App · Task'
        await self.v.step('observe')
        result=await self.run_plan(step('chat_check','@1','App - Task'),self.draft)
        self.assertIn('middle dot',result['result'])
        self.ax.AXUIElementSetAttributeValue.assert_not_called()
        self.assertEqual((await self.run_plan(step('chat_check','@1','App · Task'),self.draft))['status'],'verified')

    async def test_same_window_wrong_thread_before_write(self):
        await self.bind()
        self.map['win']['AXTitle']='Kite'
        data=await self.run_plan(self.draft)
        self.assertEqual(data['status'],'blocked')
        self.ax.AXUIElementSetAttributeValue.assert_not_called()
        self.assertEqual((await self.run_plan(step('chat_check','@1','Kite')))['status'],'blocked')

    async def test_changed_document_same_title_before_send(self):
        await self.prepare()
        self.map['win']['AXDocument']='thread:2'
        self.assertEqual((await self.run_plan(self.send))['status'],'blocked')
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_native_focus_change_within_window(self):
        await self.prepare()
        self.map[('app',100)]['AXFocusedUIElement']='other'
        self.assertEqual((await self.run_plan(self.send))['status'],'blocked')
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_wrong_draft_or_secure_field(self):
        await self.prepare()
        self.map['composer']['AXValue']='different message'
        self.assertEqual((await self.run_plan(self.send))['status'],'blocked')
        self.secure.return_value=True
        self.assertEqual((await self.run_plan(self.send))['status'],'blocked')
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_refuse_nonempty_without_replacement(self):
        await self.bind()
        self.map['composer']['AXValue']='existing'
        self.assertEqual((await self.run_plan(self.draft))['status'],'blocked')
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_switched_mid_write_no_fallback(self):
        def redirect(*args):
            self.map['win']['AXTitle']='Kite'
            return self.write(*args)
        self.ax.AXUIElementSetAttributeValue.side_effect=redirect
        await self.bind()
        self.assertEqual((await self.run_plan(self.draft))['status'],'blocked')
        self.map['win']['AXTitle']='GlidePilot'
        self.assertEqual((await self.run_plan(self.send))['status'],'blocked')
        self.ax.AXUIElementPerformAction.assert_not_called()
        self.d.execute.assert_not_called()

    async def test_cleared_composer_alone_does_not_confirm_or_replay(self):
        await self.prepare()
        def clear(*_):
            self.map['composer']['AXValue']=''
            return 0
        self.ax.AXUIElementPerformAction.side_effect=clear
        data=await self.run_plan(self.send)
        self.assertEqual(data['status'],'blocked',data)
        self.assertIn('unconfirmed',data['result'])
        await self.run_plan(self.send)
        self.assertEqual(self.ax.AXUIElementPerformAction.call_count,1)
        end=await self.run_plan(step('finish_task',text='Sent'))
        self.assertEqual(end['status'],'blocked')

    async def test_uncertain_send_does_not_block_unrelated_next_turn(self):
        await self.prepare()
        self.ax.AXUIElementPerformAction.side_effect=lambda *_:1
        self.assertEqual((await self.run_plan(self.send))['status'],'blocked')
        self.s.input_activity(time.monotonic()+4)
        self.s.delegated()
        await self.v.step('observe')
        self.assertTrue(self.s.controls.chat.locks(100))
        end=await self.run_plan(step('finish_task',text='Inspected current window'))
        self.assertEqual(end['status'],'completed',end)

    async def test_uncertain_send_recheck_remains_unconfirmed_next_turn(self):
        await self.prepare()
        self.ax.AXUIElementPerformAction.side_effect=lambda *_:1
        await self.run_plan(self.send)
        self.s.input_activity(time.monotonic()+4)
        self.s.delegated()
        await self.v.step('observe')
        self.assertEqual((await self.run_plan(step('chat_check','@1')))['status'],'blocked')
        end=await self.run_plan(step('finish_task',text='Sent'))
        self.assertEqual(end['status'],'blocked',end)
        self.assertEqual(self.ax.AXUIElementPerformAction.call_count,1)

    async def test_unidentified_bottom_editor_is_not_a_composer(self):
        self.map['composer']['AXDescription']=''
        await self.v.step('observe')
        data=await self.run_plan(self.check,self.draft)
        self.assertEqual(data['status'],'blocked',data)
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    def unlabeled(self):
        self.map['composer'].update(AXRole='AXTextField',AXDescription='',AXFocused=True)
        return self.check | dict(x=230,y=690)

    async def miss_then_click(self):
        check=self.unlabeled()
        await self.v.step('observe')
        for attempt in (self.check,check):
            result=await self.run_plan(attempt,self.draft)
            self.assertIn('Unlabeled',result['result'])
        self.assertEqual(self.s.controls.chat.failures,2)
        self.ax.AXUIElementSetAttributeValue.assert_not_called()
        out=await self.run_plan(step('click','Screen',x=230,y=690))
        self.assertEqual(out['status'],'delivered',out)
        return check

    async def test_1111_unlabeled_then_point_then_click_and_draft(self):
        check=await self.miss_then_click()
        result=await self.run_plan(check,self.draft)
        self.assertEqual(result['status'],'verified',result)
        self.ax.AXUIElementSetAttributeValue.assert_called_once_with('composer','AXSelectedText',self.text)
        self.ax.AXUIElementPerformAction.assert_not_called()
        self.assertEqual((await self.run_plan(self.draft))['status'],'blocked')
        self.ax.AXUIElementSetAttributeValue.assert_called_once()

    async def test_post_click_recovery_can_reuse_actual_point(self):
        await self.miss_then_click()
        result=await self.run_plan(self.check,self.draft)
        self.assertEqual(result['status'],'verified',result)
        self.assertIsNone(self.s.controls.chat.last_click)
        self.assertEqual((await self.run_plan(self.send))['status'],'verified')
        self.ax.AXUIElementPerformAction.assert_called_once()

    async def test_no_refund_for_different_thread(self):
        check=await self.miss_then_click()
        self.map['win']['AXTitle']='Kite'
        result=await self.run_plan(check|dict(text='Kite'),self.draft)
        self.assertIn('limit reached',result['result'])
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_post_click_guard_rechecks_point(self):
        check=await self.miss_then_click()
        result=await self.run_plan(check|dict(x=239),self.draft)
        self.assertIn('limit reached',result['result'])
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_recovery_expired_and_search_field_never_typed(self):
        check=await self.miss_then_click()
        chat=self.s.controls.chat
        gen,pid,wid,when,x,y=chat.last_click
        chat.last_click=(gen,pid,wid,when-20,x,y)
        self.assertIn('limit reached',(await self.run_plan(check,self.draft))['result'])
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_recovery_never_writes_search(self):
        check=await self.miss_then_click()
        self.map['composer']['AXSubrole']='AXSearchField'
        self.assertIn('protected',(await self.run_plan(check,self.draft))['result'])
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_recovery_never_writes_non_codex_unlabeled_field(self):
        check=await self.miss_then_click()
        self.d.running.runningApplicationWithProcessIdentifier_.return_value.bundleIdentifier.return_value='com.openai.chat'
        self.assertIn('Unlabeled',(await self.run_plan(check,self.draft))['result'])
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_recovery_never_writes_covered_editor(self):
        check=await self.miss_then_click()
        self.ax.AXUIElementCopyElementAtPosition.side_effect=lambda *_:(0,'send')
        self.assertIn('does not hit',(await self.run_plan(check,self.draft))['result'])
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_recovery_no_field_does_not_loop(self):
        check=await self.miss_then_click()
        self.map[('app',100)]['AXFocusedUIElement']=None
        with patch('accessible_controls.expose_controls',return_value=False):
            self.assertEqual((await self.run_plan(check,self.draft))['status'],'blocked')
        self.assertIn('limit reached',(await self.run_plan(check,self.draft))['result'])
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_codex_multiline_caret_on_fresh_point(self):
        self.native_codex()
        check=self.unlabeled()
        self.map['composer']['AXMultiline']=True
        await self.v.step('observe')
        self.assertEqual((await self.run_plan(check,self.draft))['status'],'verified')

    def native_codex(self,mode='marker'):
        # Reproduce 11:29:50. Native AX reports a counted structural character,
        # a collapsed caret and a writable AXSelectedText that silently does nothing.
        f=self.map['composer']
        f.update(AXValue='\n',AXNumberOfCharacters=1,AXDescription='',AXSelectedTextRange='range')
        self.ax.AXUIElementSetAttributeValue.side_effect=lambda *_:0
        q=self.d.q
        q.CGEventCreateKeyboardEvent.side_effect=lambda _,code,down:dict(down=down,code=code)
        q.CGEventKeyboardSetUnicodeString.side_effect=lambda event,size,text:event.update(text=text)
        self.written=''
        self.ax.AXValueGetValue.side_effect=lambda *_:(True,(len(self.written.encode('utf-16-le'))//2,0))
        def post(pid,event):
            self.assertEqual(pid,100)
            if not event['down']:return
            self.assertEqual(len(event['text']),1)
            self.assertNotIn(event['code'],(36,76))
            self.written+=event['text']
            if mode=='ignored':return
            if mode=='switch':self.map['win']['AXTitle']='Kite'
            if mode=='selection':f['AXSelectedText']='abc'
            f['AXValue']=self.written+('wrong' if mode=='extra' else '\n')
            f['AXNumberOfCharacters']=len(f['AXValue'].encode('utf-16-le'))//2
            if mode=='range':
                f.update(AXValue='\n',AXNumberOfCharacters=len(self.written.encode('utf-16-le'))//2)
                self.ax.AXUIElementCopyParameterizedAttributeValue.return_value=(0,self.written)
        q.CGEventPostToPid.side_effect=post

    def test_local_actual_codex_noop_ax_uses_keys_once(self):
        self.native_codex()
        self.assertIn('Verified test draft',self.local_check())
        self.assertEqual(self.written,'GlidePilot test')
        self.ax.AXUIElementSetAttributeValue.assert_not_called()
        self.ax.AXUIElementPerformAction.assert_not_called()
        self.d.q.CGEventPost.assert_not_called()

    def test_local_codex_document_focus_with_real_editable_child(self):
        self.native_codex()
        self.map['doc']=dict(AXRole='AXWebArea',AXParent='win')
        self.map['composer'].update(AXParent='doc',AXFocused=True)
        self.map[('app',100)]['AXFocusedUIElement']='doc'
        self.assertIn('Verified test draft',self.local_check())
        self.assertEqual(self.written,'GlidePilot test')
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    def test_local_stale_axvalue_requires_complete_range(self):
        self.native_codex('range')
        self.assertIn('Verified test draft',self.local_check())
        self.assertEqual(self.written,'GlidePilot test')

    async def test_long_codex_keys_requires_exact_draft_and_separate_send(self):
        self.native_codex()
        self.text='Long message 🟢 with punctuation. '*2
        await self.v.step('observe')
        check=self.check|dict(x=230,y=690)
        data=await self.run_plan(check,self.draft|dict(text=self.text))
        self.assertEqual(data['status'],'verified',data)
        self.assertEqual(self.written,self.text)
        self.ax.AXUIElementPerformAction.assert_not_called()
        self.map['composer']['AXValue']=self.text+'a'
        self.assertEqual((await self.run_plan(self.send))['status'],'blocked')
        self.ax.AXUIElementPerformAction.assert_not_called()

    def test_codex_keys_do_not_replay_ignored_events(self):
        self.native_codex('ignored')
        self.assertIn('unverified',self.local_check())
        self.assertEqual(self.written,'GlidePilot test')
        self.ax.AXUIElementSetAttributeValue.assert_not_called()
        self.ax.AXUIElementPerformAction.assert_not_called()

    def test_codex_keys_stop_on_changed_thread(self):
        self.native_codex('switch')
        self.assertIn('unverified',self.local_check())
        self.assertEqual(self.written,'G')

    def test_codex_keys_stop_on_new_selection(self):
        self.native_codex('selection')
        self.assertIn('unverified',self.local_check())
        self.assertEqual(self.written,'G')

    def test_codex_keys_do_not_accept_extra_text(self):
        self.native_codex('extra')
        self.assertIn('unverified',self.local_check())
        self.assertEqual(self.written,'GlidePilot test')
        self.ax.AXUIElementPerformAction.assert_not_called()

    def local_check(self):
        import codex_test,threading
        return codex_test.check(self.d,(-600,540),threading.Event(),unittest.mock.Mock(),time.monotonic()+5)

    async def test_local_codex_check_no_screen_network_or_send(self):
        self.unlabeled()
        self.assertIn('Verified test draft',self.local_check())
        self.ax.AXUIElementSetAttributeValue.assert_called_once_with('composer','AXSelectedText','GlidePilot test')
        self.ax.AXUIElementPerformAction.assert_not_called()
        self.s.screen.get.assert_not_called()
        self.v.c.channel.send.assert_not_called()

    async def test_local_codex_check_preserves_draft(self):
        self.unlabeled()
        self.map['composer']['AXValue']='work in progress'
        self.assertIn('empty message box',self.local_check())
        self.ax.AXUIElementSetAttributeValue.assert_not_called()
        self.d.q.CGEventPostToPid.assert_not_called()

    def test_local_check_new_mouse_click_required(self):
        import codex_test,threading
        q=self.d.q
        q.CGEventSourceSecondsSinceLastEventType.return_value=100
        self.assertIn('Timed out',codex_test.wait_for_click(self.d,threading.Event(),unittest.mock.Mock(),timeout=.1))
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    def custom_field(self):
        self.map['composer'].update(AXDescription='',AXRole='AXGroup',AXEditable=True)
        self.map['composer'].pop('AXWindow')
        self.map['composer']['AXParent']='win'
        self.map['caret']=dict(AXRole='AXStaticText',AXParent='composer')
        self.map[('app',100)]['AXFocusedUIElement']='caret'
        return self.check | dict(x=230,y=690)

    async def test_verified_click_supplies_point_for_unlabeled_editor(self):
        self.custom_field()
        await self.v.step('observe')
        out=await self.run_plan(step('click','Screen',x=230,y=690))
        self.assertEqual(out['status'],'delivered',out)
        out=await self.run_plan(self.check,self.draft)
        self.assertEqual(out['status'],'verified',out)
        self.assertIsNone(self.s.controls.chat.last_click)

    async def test_document_focus_needs_locally_focused_descendant(self):
        check=self.custom_field()
        self.map['doc']=dict(AXRole='AXWebArea',AXParent='win')
        self.map['composer'].update(AXParent='doc',AXFocused=True)
        self.map[('app',100)]['AXFocusedUIElement']='doc'
        await self.v.step('observe')
        out=await self.run_plan(check,self.draft)
        self.assertEqual(out['status'],'verified',out)
        self.map['composer']['AXFocused']=False
        self.assertEqual((await self.run_plan(self.send))['status'],'blocked')
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_range_only_web_editor(self):
        check=self.custom_field()
        self.map['composer'].pop('AXValue')
        self.map['composer']['AXNumberOfCharacters']=0
        def write(node,key,text):
            self.map[node]['AXNumberOfCharacters']=len(text)
            self.ax.AXUIElementCopyParameterizedAttributeValue.return_value=(0,text)
            return 0
        self.ax.AXUIElementSetAttributeValue.side_effect=write
        await self.v.step('observe')
        out=await self.run_plan(check,self.draft)
        self.assertEqual(out['status'],'verified',out)

    async def test_custom_caret_and_parent_window(self):
        check=self.custom_field()
        await self.v.step('observe')
        result=await self.run_plan(check,self.draft)
        self.assertEqual(result['status'],'verified',result)
        self.assertEqual(self.map['composer']['AXValue'],self.text)
        self.assertEqual((await self.run_plan(self.send))['status'],'verified')
        self.ax.AXUIElementPerformAction.assert_called_once_with('send','AXPress')

    async def test_delayed_accessibility_recovers_after_exposure(self):
        self.map[('app',100)]['AXFocusedUIElement']=None
        def expose(*args):
            self.map[('app',100)]['AXFocusedUIElement']='composer'
            return True
        with patch('accessible_controls.expose_controls',side_effect=expose) as enable:
            await self.prepare()
            enable.assert_called_once()

    async def test_visual_point_does_not_override_other_fields(self):
        check=self.custom_field()
        self.map['composer']['AXDescription']='Search chats'
        await self.v.step('observe')
        out=await self.run_plan(check,self.draft)
        self.assertIn('protected',out['result'])
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_visual_point_requires_current_pixels(self):
        check=self.custom_field()
        await self.v.step('observe')
        self.v.image.paste('black',(410,500,520,600))
        out=await self.run_plan(check,self.draft)
        self.assertIn('image changed',out['result'])
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_visual_point_wrong_target_or_window(self):
        check=self.custom_field()
        await self.v.step('observe')
        self.assertEqual((await self.run_plan(check|dict(y=400),self.draft))['status'],'blocked')
        self.assertEqual((await self.run_plan(check|dict(x=740),self.draft))['status'],'blocked')
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_no_empty_value_evidence_no_input(self):
        check=self.custom_field()
        self.map['composer'].pop('AXValue')
        await self.v.step('observe')
        self.assertIn('verify the current editor text',(await self.run_plan(check,self.draft))['result'])
        self.ax.AXUIElementSetAttributeValue.assert_not_called()
        self.d.q.CGEventPostToPid.assert_not_called()

    async def test_focus_reason_in_metadata_without_private_labels(self):
        with tempfile.TemporaryDirectory() as folder:
            self.s.record=j=Journal('stream',Path(folder),detailed=False)
            self.map['composer'].update(AXDescription='Password private field')
            await self.v.step('observe')
            await self.run_plan(self.check,self.draft)
            raw=j.path.read_text()
            self.assertNotIn(self.text,raw)
            self.assertNotIn('private field',raw)
            guards=[json.loads(l) for l in raw.splitlines() if 'chat.guard' in l]
            self.assertEqual(guards[-1]['reason'],'protected_editor')

    def emulate_pid(self,redirect=False):
        self.ax.AXUIElementIsAttributeSettable.return_value=(0,False)
        q=self.d.q
        q.CGEventCreateKeyboardEvent.side_effect=lambda _,code,down:dict(down=down)
        q.CGEventKeyboardSetUnicodeString.side_effect=lambda event,size,text:event.update(text=text)
        def post(pid,event):
            self.assertEqual(pid,100)
            if event['down']:
                self.map['composer']['AXValue']+=event['text']
                if redirect:self.map['win']['AXTitle']='Kite'
        q.CGEventPostToPid.side_effect=post

    async def test_custom_pid_input_prefix_acknowledged_and_sent_separately(self):
        self.emulate_pid()
        check=self.custom_field()
        await self.v.step('observe')
        text='A single line with café and 🌍. '*16
        out=await self.run_plan(check,self.draft|dict(text=text))
        self.assertEqual(out['status'],'verified',out)
        self.assertEqual(self.map['composer']['AXValue'],text)
        self.ax.AXUIElementSetAttributeValue.assert_not_called()
        self.d.q.CGEventPost.assert_not_called()
        self.ax.AXUIElementPerformAction.assert_not_called()
        self.assertEqual((await self.run_plan(self.send))['status'],'verified')

    async def test_wrong_thread_stops_pid_after_first_chunk(self):
        self.emulate_pid(redirect=True)
        await self.bind()
        self.assertEqual((await self.run_plan(self.draft))['status'],'blocked')
        self.assertEqual(self.d.q.CGEventPostToPid.call_count,2)
        self.assertEqual(self.map['composer']['AXValue'],self.text[:16])
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_no_replay_if_targeted_ax_write_fails(self):
        await self.bind()
        self.ax.AXUIElementSetAttributeValue.side_effect=lambda *a:1
        self.assertEqual((await self.run_plan(self.draft))['status'],'blocked')
        self.assertEqual((await self.run_plan(self.draft))['status'],'blocked')
        self.assertEqual(self.ax.AXUIElementSetAttributeValue.call_count,1)
        self.d.q.CGEventPostToPid.assert_not_called()

    async def test_preexisting_echo_no_send(self):
        await self.prepare()
        self.map['echo']['AXValue']=self.text
        self.map['win']['AXChildren'].append('echo')
        self.assertEqual((await self.run_plan(self.send))['status'],'blocked')
        self.ax.AXUIElementPerformAction.assert_not_called()

    def test_model_chat_instructions_match_mode(self):
        for enabled in (True,False):
            self.s.model_chat=enabled
            instructions=self.s.session()['delegation']['responses']['instructions']
            self.assertEqual('direct click on the visible send arrow' in instructions,enabled)
            self.assertEqual('Never use keyboard, shortcuts, raw clicks' in instructions,not enabled)
            self.assertEqual('local approval prompt' in instructions,not enabled)

    async def test_direct_draft_without_replace_once(self):
        self.s.model_chat=True
        self.s.approve=unittest.mock.Mock(return_value=False)
        self.map['composer']['AXValue']='?'
        await self.prepare()
        self.s.approve.assert_not_called()
        self.assertEqual(self.map['composer']['AXValue'],self.text)
        self.assertEqual((await self.run_plan(self.check,step('chat_draft','@1','Edited')))['status'],'verified')
        self.assertEqual(self.map['composer']['AXValue'],'Edited')
        self.s.approve.assert_not_called()
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_direct_rebind_after_manual_send(self):
        self.s.model_chat=True
        await self.prepare()
        self.map['new']=dict(self.map['composer'],AXValue='')
        self.map[('app',100)]['AXFocusedUIElement']='new'
        self.boxes['new']=self.boxes['composer']
        self.ax.AXUIElementCopyElementAtPosition.side_effect=lambda *a:(0,'new')
        self.map['win']['AXChildren']=['new','send']
        await self.next_request()
        data=await self.run_plan(self.check,step('chat_draft','@1','Next message'))
        self.assertEqual(data['status'],'verified',data)
        self.assertEqual(self.map['new']['AXValue'],'Next message')
        self.assertEqual(self.s.controls.chat.bound.field,'new')
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_model_can_click_arrow_and_release_previous_binding(self):
        self.s.model_chat=True
        await self.prepare()
        data=await self.run_plan(step('click','Screen',x=342,y=675))
        self.assertEqual(data['status'],'delivered',data)
        self.assertEqual(len(self.v.posts),3)
        self.assertIsNone(self.s.controls.chat.bound)
        self.assertFalse(self.s.controls.chat.draft_only(self.s.input_turn))
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_direct_type_and_enter(self):
        self.s.model_chat=True
        await self.bind()
        for action in (key('cmd+a'),step('type',text='This is a test'),key('enter')):
            data=await self.run_plan(action)
            self.assertEqual(data['status'],'delivered',data)
        self.assertEqual(self.fixture.k.steps(),['cmd+a','type','enter'])

    async def test_direct_codex_typing_uses_each_character(self):
        self.s.model_chat=True
        await self.bind()
        q=self.d.q
        q.CGEventCreateKeyboardEvent.side_effect=lambda _,code,down:dict(down=down)
        q.CGEventKeyboardSetUnicodeString.side_effect=lambda event,size,text:event.update(text=text)
        with patch('desktop.MacDesktop',type(self.d)):
            data=await self.run_plan(step('type',text='Hi!'))
        self.assertEqual(data['status'],'delivered',data)
        self.assertEqual([(c.args[0],c.args[1]['text']) for c in q.CGEventPostToPid.call_args_list
                          if c.args[1]['down']],[(100,'H'),(100,'i'),(100,'!')])
        self.d.execute.assert_not_called()

    async def test_direct_chat_grouped_type_and_submit(self):
        self.s.model_chat=True
        await self.bind()
        def write(action,*_):
            if action.kind=='type':self.map['composer']['AXValue']=action.text
        self.d.execute.side_effect=write
        result=await self.fixture.k.run_call(app='@1',keys=['cmd+a'],text=self.text,submit=True)
        self.assertEqual(result['status'],'delivered',result)
        self.assertEqual(self.fixture.k.steps(),['cmd+a','type','enter'])

    async def test_direct_secure_field_stays_protected(self):
        self.s.model_chat=True
        await self.bind()
        self.secure.return_value=True
        data=await self.run_plan(key('enter'))
        self.assertEqual(data['status'],'blocked')
        self.d.execute.assert_not_called()

    def fake_return(self,respond):
        q=self.d.q
        self.map['send']['AXTitle']=''
        q.CGEventCreateKeyboardEvent.side_effect=lambda _,code,down:(code,down)
        def deliver(pid,event):
            self.assertEqual(pid,100)
            self.assertEqual(event[0],36)
            if event[1] and respond:self.press('send','AXPress')
        q.CGEventPostToPid.side_effect=deliver
        return q

    async def test_120323_reverified_test_missing_send_button_uses_return_once(self):
        self.s.model_chat=True
        await self.prepare()
        await self.next_request()
        self.assertEqual((await self.run_plan(self.check,self.draft))['status'],'verified')
        self.ax.AXUIElementSetAttributeValue.assert_called_once()
        q=self.fake_return(True)
        data=await self.run_plan(self.send)
        self.assertEqual(data['status'],'verified',data)
        self.assertIn('outgoing message visible',data['result'])
        self.assertEqual(self.map['echo']['AXValue'],self.text)
        self.assertEqual(q.CGEventPostToPid.call_count,2)
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_direct_return_without_evidence_no_replay(self):
        self.s.model_chat=True
        await self.prepare()
        q=self.fake_return(False)
        for i in range(2):
            data=await self.run_plan(self.send)
            self.assertEqual(data['status'],'blocked',data)
        self.assertEqual(q.CGEventPostToPid.call_count,2)
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_direct_uncertain_native_press_does_not_send_return(self):
        self.s.model_chat=True
        await self.prepare()
        self.ax.AXUIElementPerformAction.side_effect=lambda *_:1
        data=await self.run_plan(self.send)
        self.assertEqual(data['status'],'blocked')
        self.ax.AXUIElementPerformAction.assert_called_once()
        self.d.q.CGEventPostToPid.assert_not_called()

    async def test_submit_distinguishes_echo_from_missing_button(self):
        await self.prepare()
        self.map['echo']['AXValue']=self.text
        self.map['win']['AXChildren'].append('echo')
        data=await self.run_plan(self.send)
        self.assertIn('Matching message already visible',data['result'])
        self.map['win']['AXChildren']=['composer']
        data=await self.run_plan(self.send)
        self.assertIn('No unique Send button',data['result'])
        self.ax.AXUIElementPerformAction.assert_not_called()
        self.d.q.CGEventPostToPid.assert_not_called()

    async def test_raw_keyboard_and_visual_bypass_blocked(self):
        await self.bind()
        for plan in [[step('type',text=self.text)], [key('cmd+v')], [step('visual_type','Screen',self.text,250,500)]]:
            self.assertEqual((await self.run_plan(*plan))['status'],'blocked')
        self.assertFalse(self.v.posts)
        self.d.execute.assert_not_called()

    async def test_raw_send_click_blocked_after_draft(self):
        await self.prepare()
        self.assertEqual((await self.run_plan(click()))['status'],'blocked')
        self.assertFalse(self.v.posts)

    async def test_grouped_shortcut_and_submit_blocked(self):
        await self.bind()
        result=await self.fixture.k.run_call(app='@1',keys=[],text=self.text,submit=True)
        self.assertEqual(result['status'],'blocked')
        self.d.execute.assert_not_called()

    async def test_selection_not_generic_window_name(self):
        self.map['win']['AXTitle']='ChatGPT'
        self.map['win']['AXChildren'].append('row')
        self.map['row']=dict(AXWindow='win',AXRole='AXRow',AXTitle='GlidePilot',AXSelected=True)
        await self.bind()
        self.map['row']['AXSelected']=False
        self.assertEqual((await self.run_plan(self.draft))['status'],'blocked')
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_no_title_no_guess(self):
        self.map['win']['AXTitle']='ChatGPT'
        await self.v.step('observe')
        data=await self.run_plan(self.check)
        self.assertEqual(data['status'],'blocked')
        self.ax.AXUIElementSetAttributeValue.assert_not_called()

    async def test_stale_view_refresh_does_not_apply_old_coordinates(self):
        await self.v.step('magnify',x=250,y=500)
        self.s.view=replace(self.s.view,captured=time.monotonic()-20)
        before=self.s.screen.get.call_count
        result=await self.run_plan(step('click','Detail',x=500,y=500))
        self.assertEqual(result['status'],'blocked')
        self.assertIsNone(self.s.view.crop)
        self.assertGreater(self.s.screen.get.call_count,before)
        self.assertFalse(self.v.posts)

    async def test_failure_limit_survives_observe(self):
        await self.v.step('observe')
        for _ in range(2):
            await self.run_plan(self.check | {'text':'Wrong'})
            await self.run_plan(step('observe'))
        data=await self.run_plan(self.check)
        self.assertIn('limit reached',data['result'])
        self.assertTrue(self.s.cancel.is_set())
        self.assertFalse(self.s.stop.is_set())
        self.s.input_activity(time.monotonic()+3)
        self.s.delegated()
        await self.bind()

    async def test_local_journal_no_ui_or_private_payload(self):
        with tempfile.TemporaryDirectory() as folder:
            self.s.record=j=Journal('stream',Path(folder),detailed=True)
            j('transcript.message',kind='input',message='private speech')
            j('action.result',result='blocked',reason='changed_focus')
            out=await self.run_plan(step('session_log'))
            self.assertIn(str(j.path),out['result'])
            self.assertIn('"blocked": 1',out['result'])
            self.assertNotIn('private speech',str(out))
            self.s.screen.get.assert_not_called()
            self.d.execute.assert_not_called()

    def test_standalone_operations(self):
        for invalid in ([self.check,self.draft | {'app':'@2'}],[self.draft,self.send],[self.send,key('enter')],
                        [step('chat_send','Frontmost')],[step('chat_send','@1','other')],
                        [step('session_log',text='some path')]):
            with self.assertRaises(ValueError):action_sequence.parse(dict(actions=invalid))
        options=config(True)
        self.assertIn('~/Library/Logs/GlidePilot/',options['instructions'])
        self.assertIn('chat_send',options['delegation']['responses']['instructions'])

    async def test_draft_is_not_delivery(self):
        await self.prepare()
        end=await self.run_plan(step('finish_task',text='Sent'))
        self.assertIn('No message was sent',end['result'])

    async def test_thread_change_while_capturing_result(self):
        await self.bind()
        def capture():
            self.map['win']['AXTitle']='Kite'
            return self.v.image.copy()
        self.s.screen.get.side_effect=capture
        result=await self.run_plan(self.draft)
        self.assertEqual(result['status'],'blocked',result)
        self.assertIn('Focus changed while refreshing',result['result'])
        self.assertEqual(self.ax.AXUIElementSetAttributeValue.call_count,1)
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_recheck_after_speech_never_replays_send(self):
        await self.prepare()
        self.ax.AXUIElementPerformAction.side_effect=lambda *_:1
        self.assertEqual((await self.run_plan(self.send))['status'],'blocked')
        self.s.input_activity(time.monotonic()+4)
        self.s.delegated()
        await self.v.step('observe')
        self.assertEqual((await self.run_plan(self.send))['status'],'blocked')
        self.assertEqual(self.ax.AXUIElementPerformAction.call_count,1)

    async def test_delayed_message_can_be_confirmed_without_resubmission(self):
        await self.prepare()
        self.ax.AXUIElementPerformAction.side_effect=lambda *_:1
        self.assertEqual((await self.run_plan(self.send))['status'],'blocked')
        self.press('send','AXPress')
        status=await self.run_plan(step('chat_check','@1'))
        self.assertEqual(status['status'],'verified',status)
        self.assertEqual(self.ax.AXUIElementPerformAction.call_count,1)

    async def test_changed_focus_after_send_no_success(self):
        await self.prepare()
        def switch(*args):
            self.press(*args)
            self.map['win']['AXTitle']='Kite'
            return 0
        self.ax.AXUIElementPerformAction.side_effect=switch
        self.assertEqual((await self.run_plan(self.send))['status'],'blocked')
        self.assertEqual(self.ax.AXUIElementPerformAction.call_count,1)

    async def test_no_duplicate_send_buttons(self):
        await self.prepare()
        self.map['send2']=dict(self.map['send'])
        self.map['win']['AXChildren'].append('send2')
        self.boxes['send2']=(-300,530,30,30)
        self.ax.AXUIElementCopyElementAtPosition.side_effect=lambda _,x,y,out:(0,'send2' if x>-300 else 'send' if x>=-340 else 'composer')
        self.assertEqual((await self.run_plan(self.send))['status'],'blocked')
        self.ax.AXUIElementPerformAction.assert_not_called()

    async def test_retry_limit_on_repeated_stale_view_returns_last_frame(self):
        await self.v.step('observe')
        for _ in range(3):
            self.s.view=replace(self.s.view,captured=time.monotonic()-25)
            result=await self.run_plan(click())
            self.assertEqual(result['status'],'blocked')
        self.assertIn('Retry limit reached',result['result'])
        self.assertIn('input_image',str(self.v.c.channel.send.call_args_list[-2]))
        self.assertTrue(self.s.cancel.is_set())
        self.assertFalse(self.v.posts)


class NativeInput(unittest.TestCase):
    def test_targeted_events_clear_modifiers_and_recheck_each_chunk(self):
        from core import Action
        from unittest.mock import Mock
        from providers import Cancelled
        from desktop import MacDesktop,Frame
        import threading
        d=MacDesktop.__new__(MacDesktop)
        d.q=Mock()
        d.input_allowed=Mock(return_value=True)
        d.foreground=Mock(return_value=(123,'Editor'))
        frame=Frame(b'',(500,500),(0,0,500,500),123,'Editor')
        check=Mock(side_effect=[True,False])
        with patch('desktop.time.sleep'), self.assertRaises(Cancelled):
            d.execute(Action('type','Test','routine',text='x'*45),frame,threading.Event(),guard=check)
        self.assertEqual(check.call_count,2)
        self.assertTrue(all(c.args[1]==0 for c in d.q.CGEventSetFlags.call_args_list))
        self.assertEqual([c.args[0] for c in d.q.CGEventPostToPid.call_args_list],[123,123])
        d.q.CGEventPost.assert_not_called()
