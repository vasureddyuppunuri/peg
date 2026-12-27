const $=s=>document.querySelector(s)
const canvas=$('canvas'), c=canvas.getContext('2d'), base=$('#base')
const reduced=matchMedia('(prefers-reduced-motion: reduce)')
const frames=['Parted','Open'].map(name=>{
  const img=new Image()
  img.src='assets/mouth/Pip-'+name+'.png'
  return img
})
let x=0,y=0,tx=0,ty=0,blink=performance.now()+3200
function follow(e){
  const r=base.getBoundingClientRect()
  tx=Math.tanh(((e.clientX-r.left)/r.width-.5)*5)
  ty=Math.tanh(((e.clientY-r.top)/r.height-.39)*5)
}
window.addEventListener('pointermove',follow)
window.addEventListener('pointerdown',follow)
document.addEventListener('pointerleave',()=>tx=ty=0)

function eye(cx,cy,side,lid){
  c.save()
  c.translate(cx,cy)
  c.scale(side,1)
  c.clip(new Path2D('M-32 10 C-32 -9 -19 -32 -2 -31 C15 -31 29 -4 23 15 C19 34 -32 34 -32 10'))
  const bottom=-35+lid*47
  if(lid){
    c.drawImage(base,cx-33,cy+35,66,22,-33,-35,66,68)
    c.beginPath()
    c.moveTo(-32,bottom-10)
    c.quadraticCurveTo(-5,bottom+4,25,bottom-10)
    c.strokeStyle='#3a2824'
    c.lineWidth=4
    c.stroke()
    c.beginPath()
    c.rect(-35,bottom-5,70,Math.max(0,71*(1-lid)))
    c.clip()
  }
  const white=c.createRadialGradient(-6,3,7,-5,0,34)
  white.addColorStop(0,'#fff7f5')
  white.addColorStop(.75,'#b9b1b3')
  white.addColorStop(1,'#443836')
  c.fillStyle=white
  c.fillRect(-34,-34,68,68)
  c.save()
  c.translate(side*x*10,y*6)
  c.beginPath()
  c.ellipse(0,1,24,28,0,0,7)
  c.clip()
  c.scale(side,1)
  c.drawImage(base,cx-24,cy-27,48,56,-24,-27,48,56)
  c.restore()
  c.restore()
}
const button=$('header button')
$('.cta').onclick=()=>{if($('#voice').hidden)button.click();else $('#mic').focus()}
let mode='',start=0,level=0,state=0,changed=0
function amplitude(){
  if(mode!=='reply'||!decoded)return 0
  const start=Math.floor(player.currentTime*decoded.sampleRate)
  const samples=decoded.getChannelData(0).subarray(start,start+1024)
  if(!samples.length)return 0
  let sum=0
  for(const v of samples)sum+=v*v
  return Math.sqrt(sum/samples.length)*1.45
}
// Wind tapers to zero at the roots. Only the crown's original rows move.
let lastWind=0
const tuft=document.createElement('canvas')
tuft.width=540
tuft.height=161
const hair=tuft.getContext('2d')
const fade=hair.createLinearGradient(0,0,0,161)
fade.addColorStop(0,'transparent')
fade.addColorStop(.28,'black')
fade.addColorStop(.76,'black')
fade.addColorStop(1,'transparent')
function wind(t){
  if(reduced.matches){
    if(lastWind)c.clearRect(685,60,550,165)
    lastWind=0
    return
  }
  if(t-lastWind<24)return
  lastWind=t
  hair.globalCompositeOperation='source-over'
  for(let row=62;row<223;row++){
    const amount=Math.sin(Math.PI*(row-62)/161)**2
    const drift=amount*(4.6*Math.sin(t*.0018+row*.012)+1.8*Math.sin(t*.0031+row*.034))
    hair.drawImage(base,690-drift,row,540,1,0,row-62,540,1)
  }
  hair.globalCompositeOperation='destination-in'
  hair.fillStyle=fade
  hair.fillRect(0,0,540,161)
  c.clearRect(685,60,550,165)
  c.drawImage(tuft,690,62)
}
let last=0, previousLid=0, wasReduced=false
function animate(t){
  const dt=Math.min(64,t-last)
  last=t
  wind(t)
  const ease=1-Math.exp(-dt/95)
  const moving=Math.abs(tx-x)+Math.abs(ty-y)>.002
  x+=(tx-x)*ease
  y+=(ty-y)*ease
  const lid=Math.max(0,1-Math.abs(t-blink)/105)
  if(t>blink+110)blink=t+3200+Math.random()*4200
  if(wasReduced!==reduced.matches || (!reduced.matches && (moving||lid||previousLid))){
    wasReduced=reduced.matches
    c.clearRect(810,370,306,90)
    if(!reduced.matches){
      eye(864,421,1,lid)
      eye(1066,420,-1,lid)
    }
    previousLid=lid
  }
  const rms=amplitude(t)
  level+=(rms-level)*(1-Math.exp(-dt/(rms>level?32:78)))
  const target=level>(state===2 ? .068 : .098)?2:level>(state ? .012 : .022)?1:0
  if(state!==target && t-changed>65){
    changed=t
    state+=Math.sign(target-state)
    c.clearRect(900,436,136,112)
    if(state)c.drawImage(frames[state-1],910,441,116,102,910,441,116,102)
  }
  requestAnimationFrame(animate)
}
function render(){
  const r=canvas.getBoundingClientRect(), b=base.getBoundingClientRect()
  if(!r.width||!r.height)return
  const ratio=Math.min(devicePixelRatio||1,8192/Math.max(r.width,r.height),Math.sqrt(12582912/(r.width*r.height)))
  canvas.width=Math.round(r.width*ratio)
  canvas.height=Math.round(r.height*ratio)
  const scale=b.width/1920*ratio
  c.setTransform(scale,0,0,scale,(b.left-r.left)*ratio,(b.top-r.top)*ratio)
  c.imageSmoothingEnabled=true
  c.imageSmoothingQuality='high'
  if(state)c.drawImage(frames[state-1],910,441,116,102,910,441,116,102)
  previousLid=1
}
const scene=$('.scene')
const sky=new Image()
sky.src='assets/bg.webp'
// Compare the supplied still and clean landscape once. Keep the pale face
// and belly opaque while preserving the individual dark tips of the down.
function isolate(){
  const mask=document.createElement('canvas')
  mask.width=1920
  mask.height=1080
  const g=mask.getContext('2d',{willReadFrequently:true})
  g.drawImage(sky,0,0,1920,1080)
  const backdrop=g.getImageData(0,0,1920,1080).data
  g.drawImage(base,0,0)
  const pixels=g.getImageData(0,0,1920,1080)
  const d=pixels.data
  for(let j=0;j<1080;j++)for(let i=0;i<1920;i++){
    const k=(j*1920+i)*4
    const dx=Math.abs(i-960)
    const core=((i-960)/265)**2+((j-428)/175)**2<1 ||
      (j>475&&j<975&&dx<(j<600?192:240))
    const orange=d[k]-d[k+2]>48
    const contrast=(backdrop[k+1]-d[k+1]-7)/110
    const boundary=Math.min(1,(410-dx)/30,(j-65)/24,(1020-j)/34)
    d[k+3]=255*Math.max(0,boundary)*(core||orange?1:Math.min(1,Math.max(0,contrast)))
  }
  g.putImageData(pixels,0,0)
  scene.style.maskImage='url('+mask.toDataURL()+')'
}
const phone=matchMedia('(max-width: 760px), (max-height: 500px) and (max-width: 1000px)')
function layout(){
  const w=$('main').clientWidth,h=$('main').clientHeight
  const mobile=phone.matches
  const tablet=!mobile&&w/h<=1.25
  const size=mobile?Math.min(w*2.08,h*(w/h>.8?1.32:1.52)):tablet?h*.94:h*1920/1080
  const cx=mobile?w*.5:w/h>2.1?w*.56:w*.5
  const cy=mobile?h*(w/h > .8 ? .445 : .5):tablet?h-size*9/32:h*.5
  const small=Math.min(w*(mobile?1.37:1.04),h*(mobile?1.05:1.34))
  const top=Math.max(20,h*.072)
  scene.style.width=size+'px'
  scene.style.left=cx+'px'
  scene.style.top=cy+'px'
  scene.style.setProperty('--move-x',(w*.055+small*.20-cx)+'px')
  scene.style.setProperty('--move-y',(top+small*.235-cy)+'px')
  scene.style.setProperty('--shrink',small/size)
  Object.assign($('.shadow').style,{left:cx+'px',top:(cy+size*.231)+'px',width:size*.48+'px',height:size*.049+'px'})
}
for(let i=0;i<56;i++){
  const dot=document.createElement('i')
  const r=1.5+Math.random()*3.5
  Object.assign(dot.style,{left:Math.random()*100+'%',width:r+'px',height:r+'px',
    opacity:.28+Math.random()*.56,animationDuration:12+Math.random()*18+'s',
    animationDelay:-Math.random()*32+'s','--drift':(Math.random()*90-45)+'px'})
  $('.snow').append(dot)
}
layout()
const welcome=$('#welcome')
const dismiss=()=>welcome.classList.add('finished')
const deadline=setTimeout(dismiss,5500)
const firstWave=new Promise(resolve=>setTimeout(resolve,phone.matches&&!reduced.matches?1350:0))
Promise.all([sky,base,...frames].map(im=>im.decode())).then(()=>{
  isolate()
  scene.classList.add("ready")
  render()
  const observer=new ResizeObserver(render)
  observer.observe(canvas)
  observer.observe(base)
  new ResizeObserver(layout).observe($('main'))
  window.addEventListener('resize',()=>{layout();render()})
  requestAnimationFrame(animate)
}).catch(()=>{
  // Show the intact landscape if one of the animation frames is unavailable.
  scene.classList.add('still')
}).finally(()=>{
  clearTimeout(deadline)
  firstWave.then(dismiss)
})

const pages={
  about:['Meet Baby Peg','I’m a little penguin who loves big questions. Tell me something that made you smile today, or ask me for a bedtime story.','Say hello','#contact'],
  playground:['How to play','Move your pointer to catch my eye. Choose Say hello and allow microphone access. When you see Listening, start talking.','Try it','#contact'],
  contact:['Talk to Baby Peg','Say hello to start a voice conversation.','Say hello','#home']
}
const dialog=$('dialog')
function route(){
  const page=pages[location.hash.slice(1)]
  if(!Array.isArray(page))return dialog.close()
  $('#title').textContent=page[0]
  $('dialog p').textContent=page[1]
  $('.action').textContent=page[2]
  $('.action').href=page[3]
  $('.action').onclick=e=>{e.preventDefault();dialog.close();$('.cta').click()}
  dialog.showModal()
}
dialog.onclose=()=>history.replaceState(null,'','#home')
window.onhashchange=route
route()

const keyPanel=$('#keyPanel'), keyForm=$('#keyForm'), keyStatus=$('#keyForm [role="status"]')
$('#settings').onclick=()=>keyPanel.showModal()
keyPanel.onclose=()=>{keyForm.reset();keyStatus.textContent=''}
keyForm.onsubmit=async event=>{
  event.preventDefault()
  const {password,router,eleven}=Object.fromEntries(new FormData(keyForm))
  if(!router.trim()&&!eleven.trim()){
    keyStatus.textContent='Enter at least one backup key.'
    return
  }
  const submit=keyForm.querySelector('button')
  submit.disabled=true
  keyStatus.textContent='Adding keys…'
  try{
    const response=await fetch('/settings/keys',{method:'POST',cache:'no-store',redirect:'error',
      headers:{'Content-Type':'application/json','Authorization':'Bearer '+password.trim()},
      body:JSON.stringify({router,eleven})})
    if(!keyPanel.open)return
    if(!response.ok){
      keyStatus.textContent=({400:'Check the key formats and providers.',403:'Check the owner password.',
        409:'Each provider supports up to 12 keys including the primary.',429:'Too many attempts. Wait a minute.'})[response.status]||'Could not add keys. Check the server settings.'
      return
    }
    const {added}=await response.json()
    keyForm.reset()
    keyStatus.textContent=added ? added+' backup key'+(added===1?'':'s')+' added.' : 'These keys are already configured.'
  }catch{
    if(keyPanel.open)keyStatus.textContent='Connection interrupted. Try again.'
  }finally{submit.disabled=false}
}
