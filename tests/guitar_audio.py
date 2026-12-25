"""Opt-in PCM regression check. Run python tests/guitar_audio.py after npm ci.

Requires Playwright with Edge or Chromium, NumPy and SciPy. Only synthetic
fixtures are rendered, offline. No speakers, files or audio devices required.
"""
import base64
import os
from pathlib import Path
import subprocess
import tempfile

import numpy as np
from playwright.sync_api import sync_playwright
from scipy.signal import butter, sosfilt


ROOT = Path(__file__).resolve().parents[1]
EDGE = Path('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')
CASES = {
    'nylon': 24, 'steel': 25, 'jazz': 26, 'clean': 27, 'muted': 28,
    'overdrive': 29, 'distortion': 30, 'harmonics': 31, 'dead': 30,
    'deadChord': 30, 'slap': 27, 'palm': 30, 'slide': 30, 'bend': 30,
    'sixteenths': 30, 'arpeggio': 27, 'tracks': 30, 'stop': 30, 'highLead': 30,
}

# Use the actual timeline, synth, buses and dynamics. Advance lookahead
# explicitly so wall-clock timer jitter cannot affect the offline render.
RENDER = """async ({name,program,rate,silentNoise,bypass})=>{
  const ctx=new OfflineAudioContext(2,rate,rate)
  const engine=new probe.AudioEngine()
  engine.ctx=ctx
  ctx.resume=async()=>{}
  const saved=[window.setInterval,Math.random]
  window.setInterval=()=>0
  let seed=12345
  Math.random=()=>silentNoise ? 0.5 : ((seed=Math.imul(1664525,seed)+1013904223>>>0)/2**32)
  const chord=[40,47,52,56,59,64]
  const repeated=['sixteenths','arpeggio','tracks','deadChord','slide'].includes(name)
  const effect={
    palm:{palmMute:true},slap:{slap:true},slide:{slide:'legato'},
    bend:{vibrato:true,bend:{type:'bend',semitones:2,points:[
      {offset:0,semitones:0},{offset:.4,semitones:2},{offset:1,semitones:0}]}},
  }[name]
  const beats=Array.from({length:repeated?8:1},(_,i)=>{
    const pitches=['tracks','deadChord'].includes(name)?chord:
      [name==='arpeggio'?chord[i%6]:name==='slide'?60+3*(i%2):name==='highLead'?83:64]
    return {duration:{value:repeated?16:2},notes:pitches.map((midi,j)=>({
      midi,string:j+1,type:name.startsWith('dead')?'dead':'normal',velocity:100,effect
    }))}
  })
  const score={meta:{tempo:180,timeSignature:{num:4,den:4}},measures:[{}],
    tracks:Array.from({length:name==='tracks'?3:1},(_,channel)=>({
      channel,instrument:program,pan:64,volume:100,tuning:chord,measures:[{beats}]
    }))}
  // Simulate regular pumps during rendering, keeping onended and voice
  // stealing at their actual audio times.
  const resume=OfflineAudioContext.prototype.resume.bind(ctx)
  try{
    await engine.play(score)
    if(bypass){
      engine.master.disconnect()
      for(const bus of engine.buses){bus.pan.disconnect();bus.pan.connect(ctx.destination)}
    }
    const breaks=name==='stop'?[.163]:repeated?[.1,.2,.3,.4,.5,.6]:[]
    for(const t of breaks)ctx.suspend(t).then(()=>{
      if(name==='stop')engine.stop()
      else engine.scheduler.pump(ctx.currentTime)
      return resume()
    })
    const data=(await ctx.startRendering()).getChannelData(0)
    let bytes=''
    const raw=new Uint8Array(data.buffer)
    for(let i=0;i<raw.length;i+=8192)bytes+=String.fromCharCode(...raw.subarray(i,i+8192))
    return btoa(bytes)
  }finally{[window.setInterval,Math.random]=saved}
}"""


GPIF = """<GPIF><Tracks><Track id="0"><InstrumentSet><Type>guitar</Type></InstrumentSet>
<GeneralMidi><Program>30</Program></GeneralMidi>
<Properties><Property name="Tuning"><Pitches>40 45 50 55 59 64</Pitches></Property></Properties>
</Track></Tracks><MasterBars><MasterBar><Time>4/4</Time><Bars>0</Bars></MasterBar></MasterBars>
<Bars><Bar id="0"><Voices>0 1 -1 -1</Voices></Bar></Bars>
<Voices><Voice id="0"><Beats>A</Beats></Voice><Voice id="1"><Beats>B B B B</Beats></Voice></Voices>
<Rhythms><Rhythm id="0"><NoteValue>Whole</NoteValue></Rhythm>
<Rhythm id="1"><NoteValue>Quarter</NoteValue></Rhythm></Rhythms>
<Beats><Beat id="A"><Rhythm ref="0"/><Notes>0</Notes></Beat>
<Beat id="B"><Rhythm ref="1"/><Notes>1</Notes><Tremolo>1/16</Tremolo>
<Properties><Property name="Brush"><Direction>Down</Direction></Property></Properties></Beat></Beats>
<Notes><Note id="0"><Properties><Property name="String"><String>0</String></Property>
<Property name="Fret"><Fret>0</Fret></Property></Properties></Note>
<Note id="1"><Properties><Property name="String"><String>1</String></Property>
<Property name="Fret"><Fret>0</Fret></Property><Property name="PalmMuted"><Enable/></Property>
</Properties></Note></Notes></GPIF>"""


def setup(page):
    bundle = subprocess.check_output(['node', '-e', """
        const {buildSync}=require('esbuild')
        const contents=require('node:fs').readFileSync(0,'utf8')
        process.stdout.write(buildSync({stdin:{contents,resolveDir:process.cwd()},
          bundle:true,globalName:'probe',write:false}).outputFiles[0].text)
    """], cwd=ROOT/'frontend', input=b"""
        export * from './src/services/audioEngine'
        export * from './src/services/timeline'
        export {parseGpifXml} from './src/services/offline/gpif'
    """)
    page.add_script_tag(content=bundle.decode())
    durations = page.evaluate("""async xml=>{
      const score=await probe.parseGpifXml(new TextEncoder().encode(xml))
      return probe.timeline(score).events.filter(e=>e.kind==='strike').map(e=>e.duration)
    }""", GPIF)
    print('offline GPIF durations', durations)
    assert durations == [2, .5, .5, .5, .5]
    # A sixteenth triplet occupies 1/6 of a quarter. Its written rhythm
    # must survive merging with another voice, even when the short lane ends.
    triplets = GPIF.replace('<NoteValue>Quarter</NoteValue>',
                            '<NoteValue>16th</NoteValue><PrimaryTuplet num="3" den="2"/>')
    lengths = page.evaluate("""async xml=>{
      const score=await probe.parseGpifXml(new TextEncoder().encode(xml))
      return probe.timeline(score).events.filter(e=>e.kind==='strike').map(e=>e.duration)
    }""", triplets)
    np.testing.assert_allclose(lengths, [2]+[1/12]*4)


def db(signal):
    return 10*np.log10(max(1e-16, np.mean(signal**2)))


def inspect(page, rate):
    hp = butter(6, 3500, fs=rate, btype='highpass', output='sos')
    print('case       peak    maxStep   rms       HF20dBFS   noise20dB   noise20dBFS')
    for name, program in CASES.items():
        def render(silent=False, bypass=False):
            data = page.evaluate(RENDER, dict(name=name, program=program, rate=rate,
                                             silentNoise=silent, bypass=bypass))
            return np.frombuffer(base64.b64decode(data), '<f4').astype(float)

        x = render()
        # AudioEngine primes 80 ms ahead, Chromium's compressor adds 6 ms.
        onset = slice(round(.086*rate), round(.106*rate))
        noise = x[onset] - render(True)[onset]
        hf = db(sosfilt(hp, x)[onset])
        delta = np.max(np.abs(np.diff(x)))
        assert np.isfinite(x).all() and np.std(x) > .00002, name
        if name.startswith('dead'):
            assert delta < .001 and hf < -85, name
        else:
            assert delta < {'tracks': .17, 'highLead': .045}.get(name, .025), name
            assert db(noise) < -120, name
        if name in ('overdrive', 'distortion', 'sixteenths', 'slide', 'bend'):
            assert hf < -61, name
        print(f'{name:11} {max(abs(x)):.5f} {delta:.6f}  {np.std(x):.6f}  '
              f'{hf:8.2f}   {db(noise)-db(x[onset]):9.2f}    {db(noise):8.2f}')
        if name in ('tracks', 'sixteenths'):
            raw = render(bypass=True)
            print(f'  pre-master peak {max(abs(raw)):.4f}, step {max(abs(np.diff(raw))):.6f}, '
                  f'crest dB {20*np.log10(max(abs(raw))/np.std(raw)):.2f} -> '
                  f'{20*np.log10(max(abs(x))/np.std(x)):.2f}')
        if name == 'stop':
            end = x[round(.168*rate):round(.195*rate)]
            print(f'  stop step {max(abs(np.diff(end))):.6f}')
            assert np.max(np.abs(end[-240:])) < 1e-6


if __name__ == '__main__':
    (ROOT/'.runtime').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT/'.runtime', ignore_cleanup_errors=True) as tmp:
        os.environ.update(TEMP=tmp, TMP=tmp, TMPDIR=tmp)
        with sync_playwright() as driver:
            browser = driver.chromium.launch(executable_path=str(EDGE) if EDGE.exists() else None,
                headless=True, args=['--mute-audio', '--disable-background-networking'])
            page = browser.new_page()
            setup(page)
            for rate in (48000, 44100):
                print('Chromium', browser.version, rate, 'Hz')
                inspect(page, rate)
            browser.close()
