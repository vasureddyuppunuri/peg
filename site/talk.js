const voice=$('#voice'), mic=$('#mic'), words=$('#words')
const intro="Hi there! My name is Peg. Bunny made me for you. We’ll be friends from now on!"
const unavailable="Oh oh, my brain is braining. I’m sorry, I’m not available right now. So sorry!"
if(['127.0.0.1','localhost'].includes(location.hostname)&&['8122','8121','8120','8117'].includes(location.port))
  location.replace('http://127.0.0.1:8123/')
let attempt=0,request,scrolling,consent=false,turns=[]
let nextHop=2+Math.floor(Math.random()*3), lastHop=-Infinity
function occasionalHop(){
  if(!phone.matches||reduced.matches||performance.now()-lastHop<15000)return
  if(--nextHop>0)return
  lastHop=performance.now()
  nextHop=3+Math.floor(Math.random()*3)
  scene.animate([{translate:'0 0',easing:'cubic-bezier(.18,.68,.46,1)'},
    {translate:'0 -1.8dvh',offset:.46,easing:'cubic-bezier(.58,0,.82,.35)'},
    {translate:'0 0'}],{duration:580})
}
function caption(text,duration=4000,loop=false){
  scrolling?.cancel()
  words.textContent=text
  if(phone.matches)return
  const distance=words.scrollWidth-$('#strip').clientWidth
  if(distance>0&&!reduced.matches){
    scrolling=words.animate([{transform:'translateX(0)',offset:0},{transform:'translateX(0)',offset:.1},{transform:'translateX(-'+distance+'px)',offset:.9},{transform:'translateX(-'+distance+'px)',offset:1}],
      {duration,easing:'ease-in-out',fill:'forwards',iterations:loop?Infinity:1})
  }
}
function phase(value){
  mode=value
  $('main').classList.toggle('speaking',value==='reply')
  button.setAttribute('aria-pressed',String(!!mode))
  voice.classList.toggle('busy',!!mode)
  voice.dataset.phase=value
  for(const track of stream?.getAudioTracks()||[]) track.enabled=value==='listen'
  mic.setAttribute('aria-pressed',String(enabled))
  mic.title=phone.matches?'End conversation':enabled?'Mute microphone':'Enable microphone'
  mic.setAttribute('aria-label',mic.title)
  if(value!=='listen')resetFrames()
}
function stop(){
  attempt++
  request?.abort()
  clearTimeout(resumeTimer)
  player.pause(); player.currentTime=0
  phase('')
}
function closeVoice(){
  releaseMic()
  stop()
  scrolling?.cancel()
  voice.hidden=true
  button.setAttribute('aria-expanded','false')
  turns=[]
  replay=null
  decoded=null
  player.src=introURL
  words.textContent=''
  const opener=phone.matches?$('.cta'):button
  opener.focus({preventScroll:true})
}
const player=$('#pegAudio'), introURL=player.src
let decoded=null,replay=null
// Keep sound on the browser's native player. Decode a separate copy for lip sync.
async function measure(src,id){
  try{
    const bytes=await (await fetch(src)).arrayBuffer()
    const buffer=await new OfflineAudioContext(1,1,24000).decodeAudioData(bytes)
    if(id===attempt&&!voice.hidden)decoded=buffer
  }catch{/* Animation is optional if decoding is unsupported. */}
}
function speak(text,src,done=resumeListening,playlist=null){
  const id=attempt
  replay=playlist||[{text,src}]
  decoded=null
  caption(text)
  phase('starting')
  const failed=()=>{
    if(id!==attempt)return
    phase('')
    releaseMic()
    phase('')
    caption('Sound blocked. Tap the speaker to retry.',4000,true)
  }
  player.onplaying=()=>{if(id===attempt){phase('reply');caption(text,player.duration*1000||4000);occasionalHop()}}
  player.onended=()=>{if(id===attempt){endIntro();done()}}
  player.onerror=failed
  if(player.src!==src)player.src=src
  player.play().catch(failed)
  measure(src,id)
}
$('#replay').onclick=()=>{
  if(!replay)return
  stop()
  const list=replay
  let i=0
  function play(){
    const item=list[i++]
    if(item)speak(item.text,item.src,play,list)
    else resumeListening()
  }
  play()
}
button.onclick=()=>{
  if(!voice.hidden)return closeVoice()
  voice.hidden=false
  button.setAttribute('aria-expanded','true')
  const introDone=new Promise(resolve=>{finishIntro=resolve})
  enableMic(introDone)
  speak(intro,introURL)
  mic.focus({preventScroll:true})
}
$('#close').onclick=closeVoice
window.addEventListener('keydown',e=>{if(e.key==='Escape'&&!voice.hidden)closeVoice()})
const creatorReply='I am created by Bunny.'
function creatorQuestion(text){
  const q=text.toLowerCase().replaceAll('’',"'").replace(/[.,?!]/g,' ').replace(/\s+/g,' ')
  return /\bwho (?:\w+ ){0,3}(?:created|made|built|designed|developed|invented|programmed) (?:you|u|peg)\b|\bwho(?:'s| is) (?:your|peg's) (?:creator|maker|developer)\b|\bwho (?:were you|was peg) (?:created|made|built) by\b|\byour creator(?:'s)? name\b/.test(q)
}
function sayCreator(text){
  turns=[...turns,{role:'user',content:text},{role:'assistant',content:creatorReply}].slice(-4)
  speak(creatorReply,'assets/peg-bunny.mp3')
}
async function answer(text){
  if(creatorQuestion(text))return sayCreator(text)
  const id=attempt
  phase('thinking')
  caption('Just a moment… Peg is thinking about your words…',3500,true)
  const controller=request=new AbortController()
  const timeout=setTimeout(()=>controller.abort(),55000)
  const next=[...turns,{role:'user',content:text.slice(0,700)}]
  const parts=[]
  let index=0,playing=false,finished=false
  function pump(){
    if(id!==attempt||playing)return
    const part=parts[index]
    if(!part){
      if(finished)resumeListening()
      else phase('thinking')
      return
    }
    index++
    playing=true
    speak(part.text,part.src,()=>{playing=false;pump()},parts)
  }
  try{
    const result=await fetch('/voice',{method:'POST',headers:{'Content-Type':'application/json','Accept':'application/x-ndjson'},body:JSON.stringify(next),signal:controller.signal})
    if(!result.ok)throw Error()
    const reader=result.body.getReader(), decoder=new TextDecoder()
    let pending=''
    while(true){
      const {value,done}=await reader.read()
      if(id!==attempt)return
      pending+=decoder.decode(value,{stream:!done})
      const lines=pending.split('\n')
      pending=done?'':lines.pop()
      for(const line of lines){
        if(!line.trim())continue
        const data=JSON.parse(line)
        if(!data.audio||!data.reply?.trim())throw Error()
        const reply=data.reply.trim()
        if(!parts.length&&/\bnvidia\b/i.test(reply)&&/\b(?:created|made|developed|built|creator)\b/i.test(reply)){
          controller.abort()
          return sayCreator(text)
        }
        parts.push({text:reply,src:'data:audio/mpeg;base64,'+data.audio})
        turns=[...next,{role:'assistant',content:parts.map(p=>p.text).join(' ').slice(0,700)}].slice(-4)
        pump()
      }
      if(done)break
    }
    if(!parts.length)throw Error()
  }catch{
    if(id===attempt&&!parts.length)speak(unavailable,'assets/peg-sorry.mp3')
  }finally{
    clearTimeout(timeout)
    finished=true
    if(parts.length)pump()
  }
}
let stream,ctx,node,resumeTimer,session=0,enabled=false,problem=''
let micFrames=[],lastVoice=0,voiced=0
function resetFrames(){
  micFrames=[]
  lastVoice=voiced=0
  mic.style.removeProperty('--level')
}
let finishIntro=null
function endIntro(){
  finishIntro?.()
  finishIntro=null
}
function releaseMic(){
  endIntro()
  session++
  enabled=false
  clearTimeout(resumeTimer)
  if(node){node.port.onmessage=null;node.disconnect()}
  stream?.getTracks().forEach(track=>track.stop())
  ctx?.close().catch(()=>{})
  stream=ctx=node=null
  resetFrames()
}
function resumeListening(){
  clearTimeout(resumeTimer)
  if(voice.hidden)return
  phase('')
  if(!enabled)return caption(problem||'Mic off. Tap to listen.',4000,true)
  if(!stream)return caption('Allow microphone access…')
  resumeTimer=setTimeout(()=>{
    if(!stream||!enabled||voice.hidden||mode)return
    phase('listen')
    caption('Listening…')
  },300)
}
async function enableMic(introDone=null){
  if(enabled)return
  problem=''
  if(!navigator.mediaDevices?.getUserMedia){
    problem='Use HTTPS or localhost for microphone access.'
    return resumeListening()
  }
  if(!consent){
    consent=confirm('Hands-free conversation keeps your microphone open until you stop the microphone or leave. Audio is transcribed on the PEG server. OpenRouter and its provider receive recent text, and ElevenLabs receives the reply. Continue?')
    if(!consent)return
  }
  const id=++session
  enabled=true
  phase(mode)
  try{
    ctx=new AudioContext({sampleRate:16000})
    await ctx.resume()
    if(id!==session)return
    await ctx.audioWorklet.addModule('record.js')
    if(id!==session)return
    // Avoid changing the device audio route during the greeting.
    if(introDone)await introDone
    if(id!==session)return
    const input=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true}})
    if(id!==session){input.getTracks().forEach(t=>t.stop());return}
    stream=input
    const track=input.getAudioTracks()[0]
    track.enabled=false
    track.onended=()=>{
      if(id!==session)return
      problem='Mic disconnected. Tap to reconnect.'
      releaseMic()
      phase(mode==='listen'?'':mode)
      if(!mode)resumeListening()
    }
    node=new AudioWorkletNode(ctx,'peg-recorder')
    ctx.createMediaStreamSource(stream).connect(node).connect(ctx.destination)
    node.port.onmessage=({data})=>{
      if(id!==session||mode!=='listen')return
      const pcm=new Int16Array(data.length)
      let power=0
      for(let i=0;i<data.length;i++){
        pcm[i]=Math.round(Math.max(-1,Math.min(1,data[i]))*32767)
        power+=data[i]*data[i]
      }
      const rms=Math.sqrt(power/data.length)
      mic.style.setProperty('--level',Math.min(1,rms*14))
      micFrames.push(pcm)
      if(rms>.008){
        if(!lastVoice)caption('I hear you…')
        lastVoice=micFrames.length
        voiced++
      }
      if(!lastVoice&&micFrames.length>4)micFrames.shift()
      if(lastVoice&&(micFrames.length-lastVoice>=5||micFrames.length>=220)){
        if(voiced>=2)finish(micFrames)
        else{resetFrames();caption('Listening…')}
      }
    }
    if(!mode)resumeListening()
  }catch(e){
    if(id!==session)return
    problem=e.name==='NotAllowedError'?'Allow mic access in site settings.':'Check the microphone and tap to retry.'
    releaseMic()
    phase(mode)
    if(!mode)resumeListening()
  }
}
async function finish(chunks){
  const id=attempt
  phase('thinking')
  caption('Hearing your words…')
  const pcm=new Int16Array(chunks.length*2048)
  chunks.forEach((frame,i)=>pcm.set(frame,i*2048))
  const controller=request=new AbortController()
  const timer=setTimeout(()=>controller.abort(),20000)
  try{
    const res=await fetch('/listen',{method:'POST',body:pcm,signal:controller.signal})
    if(!res.ok)throw Error()
    const {text}=await res.json()
    if(id!==attempt)return
    if(!text||/^\[.*\]$/.test(text))return resumeListening()
    answer(text.slice(0,700))
  }catch{
    if(id===attempt){
      phase('')
      caption('Please say that again.')
      resumeTimer=setTimeout(resumeListening,1300)
    }
  }finally{clearTimeout(timer)}
}
mic.onclick=()=>{
  if(phone.matches)return closeVoice()
  if(!enabled)return enableMic()
  releaseMic()
  phase(mode==='listen'?'':mode)
  if(!mode)resumeListening()
}
window.addEventListener('pagehide',closeVoice)
document.addEventListener('visibilitychange',()=>{
  if(document.hidden&&!voice.hidden)closeVoice()
})
