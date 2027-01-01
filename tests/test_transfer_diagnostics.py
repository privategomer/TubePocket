import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import Mock, patch

import hls
import pocket
from test_hls import FakeHTTPS, Response
import test_pocket


class Clock:
    now = 0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def transfer_job(clock):
    return dict(meter=pocket.Meter(clock), cancel=Event(), received=0, total=None,
                id='item1', number=1, ticket='ticket1', title='Private title', height=720,
                state='Connecting')


class TransferDiagnostics(unittest.TestCase):
    def test_direct_status_is_optional_volatile_and_uses_the_pacer_limit(self):
        clock = Clock()
        job = transfer_job(clock)
        job.update(url='https://cdn.example.org/private.mp4?token=synthetic', preallocate=True)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            queue = pocket.Queue(root, browser=lambda:False, monotonic=clock)
            queue.pacer = pocket.Pacer(clock)
            queue.active[job['id']] = job

            def status():
                return queue.action(dict(op='status'))['jobs'][0]

            self.assertNotIn('transferDiagnostics',status())
            queue.action(dict(op='settings',kib=1))
            response = test_pocket.Checks.direct_response(200,data=b'x'*128)
            chunks = iter([b'x'*51,b'x'*51,b'x'*26])

            def read(size):
                clock.advance(.5)
                part = next(chunks)
                self.assertEqual(size,len(part))
                self.assertEqual(status()['transferDiagnostics']['activeReaders'],1)
                return part

            def headers():
                clock.advance(.25)
                during_setup = status()['transferDiagnostics']
                self.assertEqual(during_setup['requestSetupMs'],250)
                self.assertNotIn('networkReadMs',during_setup)
                return response

            def completed():
                job['meter'].end(job['received'])
                self.assertEqual(status()['transferDiagnostics']['activeReaders'],0)
                self.assertEqual(status()['bps'],79)

            response.read.side_effect = read
            job['transferComplete'] = completed
            connect = Mock()
            connect.return_value.getresponse.side_effect = headers
            with patch.object(pocket,'DirectConnection',connect), \
                    patch.object(pocket,'reserve_video',lambda *args:clock.advance(.25)), \
                    patch.object(pocket.os,'fsync',lambda fd:clock.advance(.25)), \
                    patch.object(job['cancel'],'wait',side_effect=lambda delay:clock.advance(delay)):
                pocket.transfer(job,root/'media',queue.pacer)

            diagnostics = status()['transferDiagnostics']
            self.assertEqual(diagnostics,dict(kind='direct',track='file',activeReaders=0,
                bandwidthBps=1024,completed=True,requestSetupMs=250,networkReadMs=1500,
                pacingMs=125,diskWriteMs=500))
            report = json.dumps(diagnostics)
            for value in (job['url'],job['title'],str(root),'token','media.mp4'):
                self.assertNotIn(value,report)
            queue.action(dict(op='settings',kib=0))
            self.assertEqual(status()['transferDiagnostics']['bandwidthBps'],0)
            self.assertNotIn('transferDiagnostics',pocket.Queue.summary(job))
            self.assertEqual(pocket.save_measurements(status()),dict(received=128,total=128,bps=79,selectedHeight=None))

    def test_overlapping_hls_reads_count_two_reader_seconds(self):
        clock = Clock()
        job = transfer_job(clock)
        url = 'https://cdn.example.org/source.m3u8?synthetic=token'
        manifest = (b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\none.ts\n'
                    b'#EXTINF:1,\ntwo.ts\n#EXT-X-ENDLIST\n')
        release = Event()
        reading = [Event(),Event()]

        class HeldResponse(Response):
            def __init__(self, reader):
                super().__init__(b'x'*64)
                self.reader = reader

            def read1(self, size):
                reading[self.reader].set()
                if not release.wait(3):
                    raise AssertionError('Fixture failed to release reader')
                return super().read1(size)

        network = FakeHTTPS({url:manifest,'https://cdn.example.org/one.ts':lambda:HeldResponse(0),
                               'https://cdn.example.org/two.ts':lambda:HeldResponse(1)})
        client = hls.Client(network,'fixture')
        job.update(hls=client.review(job['id'],url,720)[0],hlsParallel=2)
        failure = []

        def complete():
            job['meter'].end(job['received'])
            # Stop at the transfer boundary before the synthetic bytes reach FFmpeg.
            raise StopIteration

        def download(stage):
            try:
                hls.transfer(client,job,stage,pocket.Pacer(clock),reserve=None)
            except StopIteration:
                return
            except Exception as error:
                failure.append(error)

        job['transferComplete'] = complete
        with TemporaryDirectory() as folder:
            thread = Thread(target=download,args=(Path(folder)/'assembled',))
            thread.start()
            try:
                self.assertTrue(all(gate.wait(3) for gate in reading))
                clock.advance(1)
                speed, idle, snapshot = job['meter'].snapshot(0,0)
                self.assertIsNone(speed)
                self.assertEqual(idle,1)
                self.assertEqual(snapshot,dict(kind='hls',track='main',activeReaders=2,
                    bandwidthBps=0,completed=False,requestSetupMs=0,networkReadMs=2000,
                    coordinationMs=0,pacingMs=0))
            finally:
                release.set()
                thread.join(3)
            self.assertFalse(thread.is_alive())
        self.assertEqual(failure,[])
        self.assertEqual(job['segmentsDone'],2)
        speed, idle, snapshot = job['meter'].snapshot(job['received'],0)
        self.assertEqual((speed,idle),(128,None))
        self.assertEqual(snapshot['networkReadMs'],2000)
        self.assertEqual(snapshot['diskWriteMs'],0)
        self.assertEqual(snapshot['activeReaders'],0)
        self.assertTrue(snapshot['completed'])

    def test_timed_failure_and_retry_do_not_reuse_measurements(self):
        clock = Clock()
        meter = pocket.Meter(clock)
        meter.begin_attempt('hls')
        meter.begin(1024)
        meter.select_track('audio')
        with self.assertRaisesRegex(RuntimeError,'broken'):
            with meter.reader(), meter.measure('networkReadMs'):
                clock.advance(2)
                raise RuntimeError('broken')
        clock.advance(10)
        _, _, report = meter.snapshot(1024,0)
        self.assertEqual(report['networkReadMs'],2000)
        self.assertFalse(report['completed'])
        self.assertEqual(report['activeReaders'],0)
        meter.begin_attempt('direct','file')
        self.assertEqual(meter.snapshot(0,0),(None,None,
            dict(kind='direct',track='file',bandwidthBps=0,activeReaders=0,completed=False)))


if __name__ == '__main__':
    unittest.main()
