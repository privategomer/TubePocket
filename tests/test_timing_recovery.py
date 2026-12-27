import unittest
import hls


class Timing(unittest.TestCase):
    def test_two_frame_start_and_bounded_pes_rounding(self):
        def detect(extra=0):
            samples=[b'video,0,9090,3600,0']
            for i in range(120):
                if i==60:
                    samples.append(b'video,0,12690,3600,100')
                error=0 if i<12 else (-3840,-3900,-2040,-3885)[(i//12-1)%4]
                dts=9090+i*1920+error+(extra if i==77 else 0)
                pos=10+i if not i%12 and i<60 else 110 if not i%12 else 'N/A'
                samples.append(f'audio,1,{dts},1920,{pos}'.encode())
            return hls.clock_repair(samples,[100,200],{},lambda:None,48000)
        self.assertEqual(detect(),hls.ClockRepair('aac',start_shift_ticks=-3840))
        self.assertIsNone(detect(1920))
        self.assertIsNone(detect(-1920))


class TrailingAudio(unittest.TestCase):
    def test_quiet_audio_overhang_requires_continuous_aligned_video(self):
        import subprocess
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            def fixture(name, seconds, sound='anullsrc=r=44100:cl=stereo', filters=()):
                path = Path(folder) / (name+'.mp4')
                subprocess.run(['/usr/bin/ffmpeg','-nostdin','-v','error','-f','lavfi','-i',
                                'color=s=160x120:r=24:d=3.25','-f','lavfi','-t',str(seconds),
                                '-i',sound,*filters,'-c:v','libx264','-bf','0','-c:a','aac',path],check=True)
                return path
            quiet = fixture('quiet',3.64)
            with self.assertRaises(hls.Problem) as mismatch:
                hls.verify(fixture('short',3.789),120,3.789)
            self.assertEqual(mismatch.exception.issue,dict(reason='duration_mismatch',track='video',deltaMs=-539))
            for path,seconds in [(fixture('audible',3.64,'sine=frequency=600:sample_rate=44100'),3.64),
                                 (fixture('too-long',3.85),3.85),(quiet,3.72),
                                 (fixture('gap',3.64,filters=('-vf',r'select=not(eq(n\,34))','-fps_mode','vfr')),3.64)]:
                with self.subTest(name=path.name,duration=seconds), self.assertRaises(hls.Problem):
                    hls.verify(path,120,seconds)
            self.assertAlmostEqual(hls.verify(quiet,120,3.64),390,delta=2)
