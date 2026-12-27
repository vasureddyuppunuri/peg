class PegRecorder extends AudioWorkletProcessor {
  constructor(){
    super()
    this.frame=new Float32Array(2048)
    this.index=0
  }
  process(inputs){
    const channel=inputs[0]?.[0]
    if(channel)for(const sample of channel){
      this.frame[this.index++]=sample
      if(this.index===this.frame.length){
        this.port.postMessage(this.frame)
        this.index=0
      }
    }
    return true
  }
}
registerProcessor('peg-recorder',PegRecorder)
