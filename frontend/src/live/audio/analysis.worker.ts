import {extractAudioFingerprintFromPcm} from './audioFingerprint'

self.onmessage=({data}:{data:{samples:Float32Array,sampleRate:number}})=>{
  const {samples,sampleRate}=data
  const peaks=new Float32Array(1200)
  for(let i=0;i<samples.length;i++){
    const k=Math.floor(i*peaks.length/samples.length)
    peaks[k]=Math.max(peaks[k],Math.abs(samples[i]))
  }
  const frames=extractAudioFingerprintFromPcm(samples,sampleRate,.02)
  self.postMessage({peaks,frames,duration:samples.length/sampleRate})
}
