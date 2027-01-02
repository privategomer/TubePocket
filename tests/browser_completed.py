"""Keep the Firefox panel mounted across actual Queue lifetime changes."""
import shutil
import threading
from unittest.mock import patch

import pocket
from test_completed_history import additional_results, historical_saves


def check_completed_restart(js,click,click_node,web,request,url,tmp,until):
    before = web.queue
    storage = tmp/'completed-restart'
    library,_ = historical_saves(storage)
    clock = [1000.]

    def start():
        return pocket.Queue(library,prefs=storage/'settings.json',on_demand=True,
                            browser=lambda:False,monotonic=lambda:clock[0])

    def replace(previous,*,idle=True):
        if idle:
            previous.tick(clock[0])
            clock[0] += pocket.IDLE_SECONDS
            previous.tick(clock[0])
        else:
            assert previous.control(b'stop')['note']=='Stopping'
        assert previous.stopping
        web.queue = start()
        return web.queue

    web.queue = initial = start()
    try:
        request('/url',{'url':url+'/web/paired-selection#completed-restart'})
        until(lambda:js("return typeof window.openPocket==='function'"))
        js('window.openPocket()')
        until(lambda:js("return $('done')?.textContent==='Completed (9)'"))
        click('done')
        click_node('#entries .queueMore > summary')
        ticket = initial.history[0]['ticket']
        js("""window.mountedPanel=root.host;
            const entries=$('entries'); const open=entries.querySelector('.openCompletedFile');
            open.focus({preventScroll:true}); window.completedScroll=$('jobs').scrollTop;""")
        restarted = replace(initial)
        assert restarted.history[0]['ticket']!=ticket
        assert js(f"return $('entries').firstElementChild.dataset.ticket==='{ticket}'")
        with patch.object(restarted,'start_file_opener') as opener:
            opener.return_value.wait.return_value = 0
            click_node('#entries .openCompletedFile')
            until(lambda:opener.called)
            opener.assert_called_once_with(str(library/restarted.history[0]['filename']))
        js("""$('entries').querySelector('.openCompletedFile').focus({preventScroll:true});
            document.dispatchEvent(new Event('visibilitychange'));""")
        until(lambda:js(f"return $('entries').firstElementChild.dataset.ticket==='{restarted.history[0]['ticket']}'"))
        assert js("""return root.host===window.mountedPanel &&
            root.activeElement===$('entries').querySelector('.openCompletedFile') &&
            $('jobs').scrollTop===window.completedScroll;""")
        click('listButton')
        click('clear')
        until(lambda:js("return $('done').textContent==='Completed (0)'"))
        assert js("return !$('queueMaintenance').matches(':popover-open')")
        additional_results(restarted,library)
        click('refreshCompleted')
        until(lambda:js("return $('done').textContent==='Completed (100)'"))
        assert js("return !$('entries').innerText.includes('Synthetic save') && $('entries').children.length===100")
        click('settings')
        click_node('#historyControls > summary')
        click('historyUnverified')
        until(lambda:js("return root.querySelectorAll('.manualDialog .manualVideo').length===9"))
        click_node('.manualDialog .dialogBody > button')
        assert js("return root.querySelector('.manualDialog footer').innerText.includes('9 selected')")

        # The mounted dialog still has its first helper's tokens when the user confirms.
        token_count = len(restarted.manual_reviews)
        assert token_count==9
        final = replace(restarted)
        assert not final.manual_reviews
        with patch.object(final,'start_file_opener') as opener:
            opener.return_value.wait.return_value = 0
            for index in range(1,10):
                click_node(f'.manualDialog fieldset:nth-of-type({index}) > button')
                until(lambda:opener.call_count==index)
        click_node('.manualDialog footer .actionRow button:last-child')
        until(lambda:js("return !root.querySelector('.manualDialog[open]') && $('historyUnverified').hidden"))
        assert len(final.history)==100
        verified = [slot for slots in final.details.values() for slot in slots
                    if slot and slot.get('manual',{}).get('accepted')]
        assert len(verified)==9
        assert js('return root.host===window.mountedPanel')
        print('PASS · Mounted Completed and history review survive helper restart, recent clearing, and 105 later saves')

        storage = tmp/'completed-changed-removal'
        library,archive = historical_saves(storage,2,originals=True)
        web.queue = compared = start()
        click('done')
        click('refreshCompleted')
        click('settings')
        until(lambda:js("return $('historyUpgrades').textContent==='Finish upgrades (2)'"))
        click('historyUpgrades')
        until(lambda:js("return root.querySelectorAll('.manualDialog .manualCopy').length===2"))
        click_node('.manualDialog .dialogBody > button')
        click_node('.manualDialog fieldset:nth-of-type(2) .manualCopy input')
        js("""window.removalPrompts=[];window.confirm=message=>{removalPrompts.push(message);return true;};
            const frame=root.querySelector('.manualDialog .dialogBody');
            frame.scrollTop=20;window.reviewScroll=frame.scrollTop;
            window.excludedCopy=frame.querySelector('fieldset:nth-of-type(2) .manualCopy input');""")
        assert js("return root.querySelector('.manualDialog footer').innerText.includes('1 permanent removal')")
        original = archive/'Original 2.mp4'
        swapped = archive/'replacement.mp4'
        shutil.copyfile(original,swapped)
        swapped.replace(original)
        renewed = replace(compared,idle=False)
        action = renewed.action
        submissions = []
        delayed,release = threading.Event(),threading.Event()
        delay_preflight = False

        def record(data):
            if data['op']=='finishUpgrades':
                submissions.append(data)
            if delay_preflight and data['op']=='reviewUnverified' and data.get('reviewToken') and not delayed.is_set():
                delayed.set()
                assert release.wait(10)
            return action(data)

        def open_removal_confirmation():
            click_node('.manualDialog footer .actionRow button:last-child')
            until(lambda:js("""const prompt=root.querySelector('.manualRemovalConfirmation[open]');
                return !!prompt && prompt.innerText.includes('1 older copy') &&
                    root.activeElement===prompt.querySelector('button');"""))

        def confirm_removal():
            click_node('.manualRemovalConfirmation[open] .permanent')

        with patch.object(renewed,'action',side_effect=record):
            click_node('.manualDialog footer .actionRow button:last-child')
            until(lambda:js("return root.querySelector('.manualDialog footer').innerText.includes('Review evidence changed')"))
            assert not submissions and original.exists()
            assert js("""const frame=root.querySelector('.manualDialog .dialogBody');
                return !removalPrompts.length && frame.scrollTop===reviewScroll &&
                    window.excludedCopy===frame.querySelector('fieldset:nth-of-type(2) .manualCopy input') &&
                    [...frame.querySelectorAll('.manualCopy input')].every(input=>!input.checked);""")
            click_node('.manualDialog fieldset:nth-of-type(1) .manualCopy input')
            open_removal_confirmation()
            until(lambda:renewed.review_until>clock[0])
            clock[0] += 11
            until(lambda:renewed.review_until>clock[0])
            assert renewed.update_readiness()[0]=='busy' and not submissions
            shutil.copyfile(original,swapped)
            swapped.replace(original)
            confirm_removal()
            until(lambda:js("return root.querySelector('.manualDialog footer').innerText.includes('Review evidence changed')"))
            assert not submissions and original.exists()
            click_node('.manualDialog fieldset:nth-of-type(1) .manualCopy input')
            open_removal_confirmation()
            delay_preflight = True
            confirm_removal()
            try:
                until(delayed.is_set)
                click_node('.manualDialog fieldset:nth-of-type(2) .manualCopy input')
            finally:
                release.set()
            until(lambda:js("return root.querySelector('.manualDialog footer').innerText.includes('Selection changed')"))
            assert not submissions and original.exists()
            click_node('.manualDialog fieldset:nth-of-type(2) .manualCopy input')
            open_removal_confirmation()
            confirm_removal()
            until(lambda:js("return !root.querySelector('.manualDialog[open]')"))
        assert len(submissions)==1
        assert not original.exists() and (archive/'Original 1.mp4').exists()
        assert js("return !removalPrompts.length")
        print('PASS · Removal confirmation renews the review lease and rechecks evidence and selections')
    finally:
        request('/url',{'url':url+'/finished'})
        web.queue = before
