'use strict';
// A private, short-lived mirror. No screenshots, uploads, recording, sound,
// clipboard, pointer or keyboard control. Only a direct user click can start it.
(() => {
 const limit=5*60*1000;
 let active=null;
 function supported(){
  return typeof state!=='undefined'&&state?.desktop===true&&!state.phone&&
   window===window.top&&window.isSecureContext===true&&
   typeof navigator.mediaDevices?.getDisplayMedia==='function';
 }
 function trusted(click){
  return click instanceof Event&&click.type==='click'&&click.isTrusted&&
   (!navigator.userActivation||navigator.userActivation.isActive);
 }
 function discard(stream){
  for(const track of stream.getTracks())track.stop();
 }
 function open(host,click,onEnd){
  if(!supported()||document.hidden||!host?.isConnected||host.ownerDocument!==document||!trusted(click))
   throw Error('Select Screen on this desktop to preview a window.');
  active?.close();
  let closed=false,requested=false,timer,deadline=0,video=null,stream=null;
  const card=document.createElement('div');
  card.className='mb-welcome';
  const heading=document.createElement('strong');
  heading.textContent='Local screen preview';
  const info=document.createElement('span');
  info.textContent='Preview for up to 5 minutes. No sound, recording, remote control or sharing with models.';
  const start=document.createElement('button');
  start.type='button';
  start.className='mb-choose-screen';
  start.textContent='Choose a window or screen';
  card.append(heading,info,start);
  function close(){
   if(closed)return;
   closed=true;
   clearTimeout(timer);
   document.removeEventListener('visibilitychange',visibility);
   window.removeEventListener('pagehide',stop);
   window.removeEventListener('pageshow',visibility);
   start.removeEventListener('click',request);
   if(stream){
    stream.removeEventListener('inactive',stop);
    for(const track of stream.getTracks())track.removeEventListener('ended',stop);
    discard(stream);
    stream=null;
   }
   if(video){
    video.removeEventListener('error',failed);
    video.srcObject=null;
    video.remove();
    video=null;
   }
   card.remove();
   if(active===view)active=null;
  }
  function end(message=''){
   if(closed)return;
   close();
   onEnd(message);
  }
  function stop(){end()}
  function failed(){end('Could not show this preview. Try a different window.')}
  function expired(){end('Screen preview ended after 5 minutes.')}
  function available(){
   return !closed&&supported()&&!document.hidden&&host.isConnected&&host.ownerDocument===document&&
    (!deadline||Date.now()<deadline);
  }
  function visibility(){
   if(!available())stop();
  }
  async function request(event){
   if(requested||!trusted(event)||event.currentTarget!==start||!available()||!card.isConnected)return;
   requested=true;
   start.disabled=true;
   start.textContent='Waiting for your selection…';
   // Start the limit before the native prompt, including time spent choosing.
   deadline=Date.now()+limit;
   timer=setTimeout(expired,limit);
   try{
    const selection=await navigator.mediaDevices.getDisplayMedia({
     video:true,audio:false,selfBrowserSurface:'exclude',systemAudio:'exclude',surfaceSwitching:'exclude'
    });
    // The browser owns the chooser. Stop a late result even after our panel
    // was closed, hidden or replaced by another participant or room.
    if(!available()||!card.isConnected){
     discard(selection);
     return stop();
    }
    stream=selection;
    const tracks=stream.getTracks();
    if(tracks.length!==1||tracks[0].kind!=='video'||tracks[0].readyState!=='live')return failed();
    tracks[0].addEventListener('ended',stop,{once:true});
    stream.addEventListener('inactive',stop,{once:true});
    video=document.createElement('video');
    video.className='mb-screen-preview';
    video.setAttribute('aria-label','Local screen preview');
    video.disablePictureInPicture=true;
    video.disableRemotePlayback=true;
    video.playsInline=true;
    video.muted=true;
    video.controls=false;
    video.addEventListener('error',failed,{once:true});
    video.srcObject=stream;
    host.replaceChildren(video);
    await video.play();
   }catch(error){
    if(error?.name==='NotAllowedError'||error?.name==='AbortError')
     end('Screen selection cancelled or denied.');
    else failed();
   }
  }
  const view=Object.freeze({close});
  active=view;
  host.replaceChildren(card);
  start.addEventListener('click',request);
  document.addEventListener('visibilitychange',visibility);
  window.addEventListener('pagehide',stop);
  window.addEventListener('pageshow',visibility);
  return view;
 }
 window.MeritScreenView=Object.freeze({supported,open});
})();
