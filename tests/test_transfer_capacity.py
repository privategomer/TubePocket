"""Exercise the real queue with workers gated at synthetic I/O boundaries."""
from contextlib import ExitStack
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryDirectory
from threading import Condition, Event
import unittest
from unittest.mock import patch

import pocket
import test_pocket
from test_hls import FakeHTTPS, Response
from test_reliability import NEW, PAGE, row


class TransferCapacity(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(TemporaryDirectory()))
        self.now = 0
        self.arrivals = Queue()
        self.gates = {}
        self.damaged = False
        self.q = pocket.Queue(self.root, self.fetch, browser=lambda:False,
                              monotonic=lambda:self.now, clock=lambda:1700000000+self.now)
        self.q.action(dict(op='settings',rights=True,metadata=False,embeddingMode='off'))
        self.patch = stack.enter_context
        self.patch(patch.object(pocket,'verify',self.verify))
        self.patch(patch.object(pocket.random,'uniform',return_value=0))
        self.patch(patch.object(pocket,'review_direct'))
        self.patch(patch.object(pocket.hls,'verify_direct_audio'))
        self.q.discover = self.discover
        self.finished = Condition(self.q.guard)
        run = self.q.run

        def worker(job):
            try:
                run(job)
            finally:
                with self.finished:
                    self.arrivals.put(f"done{job['number']}")
                    self.finished.notify_all()
        self.q.run = worker

    def block(self, stage):
        with self.q.guard:
            if self.q.stopping:
                raise pocket.Problem('Cancelled')
            gate = Event()
            self.gates[stage] = gate
            self.arrivals.put(stage)
        if not gate.wait(10):
            raise pocket.Problem('Fixture gate stalled')

    def expect(self, *stages):
        # Arrival order among simultaneous workers has no scheduling significance.
        seen = []
        try:
            for stage in stages:
                seen.append(self.arrivals.get(timeout=3))
        except Empty:
            self.fail(f'Expected {stages}, received {seen}')
        self.assertCountEqual(seen,stages)

    def release(self, stage, at=0):
        self.now = at
        self.gates[stage].set()

    def fetch(self, job, path, pacer):
        number = 'replacement' if job.get('recovery') else str(job['number'])
        job['state'] = 'Downloading'
        job['meter'].begin()
        self.block('fetch'+number)
        size = path.write_text(number)
        job.update(received=size,total=size)
        job['meter'].record(size)

    def verify(self, path, *args, **kwargs):
        number = path.read_text()
        self.block('verify'+number)
        if self.damaged and number=='1':
            raise pocket.Problem('Damaged fixture',reason='verification_failed')
        return dict(width=1920,height=1080,codec_name='h264',duration=1)

    def discover(self, *args):
        self.block('discovery')
        return dict(files=[dict(url=NEW+'?alternate',height=1080,ext='mp4')],streams=[])

    def submit(self, count, parallel=2, first=None):
        self.q.action(dict(op='settings',parallel=parallel))
        rows = [first or row(url=NEW)]
        rows.extend(row(f'https://example.org/video/{i}',NEW+f'?id={i}') for i in range(2,count+1))
        self.ids = [item['info']['id'] for item in rows]
        self.addCleanup(self.stop_workers)
        status = self.q.action(dict(op='submit',version=3,approved=True,destination=str(self.root),rows=rows))
        self.assertEqual(len(status['added']),count)
        return status['added']

    def stop_workers(self):
        # Also release late arrivals on assertion failures, before unpatching I/O.
        with self.finished:
            self.q.finish_stop()
            for gate in self.gates.values():
                gate.set()
            self.assertTrue(self.finished.wait_for(lambda:not self.q.active,3))

    def wait_for_stage(self, number, stage):
        with self.q.capacity:
            self.assertTrue(self.q.capacity.wait_for(
                lambda:self.q.active[self.ids[number-1]]['state']==stage,3),stage)

    def test_third_starts_during_verification_and_durations_survive_checkpoint(self):
        self.submit(3)
        self.expect('fetch1','fetch2')
        self.assertEqual(len(self.q.active),2)
        self.release('fetch1',3)
        self.expect('verify1','fetch3')
        jobs = self.q.action(dict(op='status'))['jobs']
        self.assertEqual([j['state'] for j in jobs],['Verifying','Downloading','Downloading'])
        self.now = 4
        for _ in range(2):
            active = self.q.action(dict(op='status'))['jobs']
            self.assertEqual([(j['transferMs'],j['processingMs']) for j in active],
                             [(3000,1000),(4000,0),(1000,0)])
        self.release('verify1',5)
        self.expect('done1')
        saved, = self.q.action(dict(op='status'))['completed']
        for item in (saved,pocket.session_row(saved,completed=True)):
            self.assertEqual((item.get('transferMs'),item.get('processingMs'),item.get('recoveryMs')),
                             (3000,2000,0))

    def test_third_processor_waits_and_backlog_is_bounded(self):
        self.submit(6,parallel=3)
        self.expect('fetch1','fetch2','fetch3')
        self.release('fetch1')
        self.expect('verify1','fetch4')
        self.release('fetch2')
        self.expect('verify2','fetch5')
        self.release('fetch3')
        self.wait_for_stage(3,'Waiting to process')
        self.assertEqual(len(self.q.active),5)
        self.assertEqual([job['number'] for job in self.q.waiting],[6])
        self.release('verify1')
        self.expect('done1','fetch6','verify3')

    def test_single_processor_pause_priority_and_cancel(self):
        tickets = self.submit(3,parallel=1)
        self.expect('fetch1')
        self.q.action(dict(op='pause',paused=True))
        self.q.action(dict(op='next',id=self.ids[2],ticket=tickets[2]))
        self.release('fetch1')
        self.expect('verify1')
        self.assertEqual([job['number'] for job in self.q.waiting],[3,2])
        self.q.action(dict(op='pause',paused=False))
        self.expect('fetch3')
        self.release('fetch3')
        self.wait_for_stage(3,'Waiting to process')
        self.q.action(dict(op='cancel',id=self.ids[2],ticket=tickets[2]))
        self.expect('done3','fetch2')
        self.assertEqual(self.q.failed[self.ids[2]]['state'],'Cancelled')
        self.assertFalse(self.q.history)

    def test_pending_recovery_precedes_new_transfer_without_oversubscription(self):
        self.damaged = True
        self.submit(4,first=row(url=NEW,fixed=True))
        self.expect('fetch1','fetch2')
        self.release('fetch1',3)
        self.expect('verify1','fetch3')
        self.release('verify1',5)
        self.wait_for_stage(1,'Checking alternatives')
        with self.q.guard:
            self.assertEqual([job['number'] for job in self.q.recoveries],[1])
            recovered = self.q.active[self.ids[0]]
            self.assertIsNotNone(recovered['meter'].read(recovered['received'])[0])
            waiting = self.q.summary(recovered)
            self.assertEqual(waiting['recoveryStage'],'waiting')
            self.assertEqual(waiting['recoveryStatus'],'Media verification failed · Waiting for a download slot')
            self.assertIsNone(waiting['bps'])
            self.assertIsNone(waiting['idle'])
            self.assertNotIn('discovery',self.gates)
            self.assertEqual([job['number'] for job in self.q.waiting],[4])
        self.release('fetch2',9)
        self.expect('verify2','discovery')
        checking = self.q.summary(self.q.active[self.ids[0]])
        self.assertEqual(checking['recoveryStage'],'checking')
        self.assertEqual(checking['recoveryStatus'],
                         'Media verification failed · Checking other 1080p sources · Attempt 1 of 2')
        self.assertIsNone(checking['bps'])
        self.release('discovery',10)
        self.expect('fetchreplacement')
        downloading = self.q.summary(self.q.active[self.ids[0]])
        self.assertEqual(downloading['recoveryStage'],'downloading')
        self.assertEqual(downloading['recoveryStatus'],'Downloading another 1080p version')
        self.assertEqual(downloading['received'],0)
        self.assertEqual([job['number'] for job in self.q.waiting],[4])
        self.release('fetchreplacement',12)
        self.expect('verifyreplacement','fetch4')
        self.release('verifyreplacement',14)
        self.expect('done1')
        saved, = self.q.history
        self.assertEqual(saved['number'],1)
        self.assertEqual((saved['transferMs'],saved['processingMs'],saved['recoveryMs']),(5000,4000,5000))

    def test_cancelling_pending_recovery_leaves_no_reservation(self):
        self.damaged = True
        tickets = self.submit(3,parallel=1)
        self.expect('fetch1')
        self.release('fetch1')
        self.expect('verify1','fetch2')
        self.release('verify1')
        self.wait_for_stage(1,'Checking alternatives')
        self.q.action(dict(op='cancel',id=self.ids[0],ticket=tickets[0]))
        self.expect('done1')
        self.assertEqual(len(self.q.recoveries),0)
        self.assertNotIn('discovery',self.gates)
        self.release('fetch2')
        self.expect('verify2','fetch3')

    def test_direct_releases_after_last_byte_before_fsync(self):
        def read(size):
            self.block('read')
            return b'1'

        def transfer(job,path,pacer):
            fetch = pocket.transfer if job['number']==1 else self.fetch
            fetch(job,path,pacer)

        self.q.fetch = transfer
        connection = self.patch(patch.object(pocket,'DirectConnection'))
        response = test_pocket.Checks.direct_response(200,data=b'1')
        response.read.side_effect = read
        connection.return_value.getresponse.return_value = response
        self.patch(patch.object(pocket.os,'fsync',lambda fd:self.block('flush')))
        self.submit(2,parallel=1)
        self.expect('read')
        self.assertEqual(len(self.q.active),1)
        self.release('read',3)
        self.expect('flush','fetch2')
        self.release('flush',4)
        self.expect('verify1')
        self.release('verify1',6)
        self.expect('done1')
        saved, = self.q.history
        self.assertEqual((saved['transferMs'],saved['processingMs']),(3000,3000))

    def test_hls_releases_on_last_segment_before_assembly(self):
        def segment():
            self.block('segment')
            return Response(b'fixture')
        def assemble(job,path,*args):
            self.block('assemble')
            path.write_text('1')
        url = 'https://cdn.example.org/source.m3u8'
        manifest = b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nlast.ts\n#EXT-X-ENDLIST\n'
        network = FakeHTTPS({url:manifest,'https://cdn.example.org/last.ts':segment})
        self.patch(patch.object(pocket,'DirectConnection',network))
        self.patch(patch.object(pocket.hls,'assemble',assemble))
        self.patch(patch.object(pocket.hls,'verify',return_value=0))
        first = row(PAGE)
        choice = self.q.action(dict(op='reviewHls',id=first['info']['id'],version=3,
                                    approved=True,url=url,height=1080))['options'][0]['choice']
        first['best'] = dict(kind='hls',ext='mp4',height=1080,choice=choice)
        self.submit(2,parallel=1,first=first)
        self.expect('segment')
        self.assertEqual(len(self.q.active),1)
        self.release('segment',2)
        self.expect('assemble','fetch2')
        active = self.q.action(dict(op='status'))['jobs'][0]
        self.assertEqual((active['state'],active['segmentsDone']),('Assembling',1))
        self.release('assemble',5)
        self.expect('verify1')
        self.release('verify1',6)
        self.expect('done1')
        saved, = self.q.history
        self.assertEqual((saved['transferMs'],saved['processingMs']),(2000,4000))
