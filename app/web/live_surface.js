'use strict';
// The live view is a user-operated, cross-origin frame. Reader text and live
// frame contents never cross this boundary. Loading a frame does not prove
// that the remote site accepted embedding.
(() => {
 const featurePolicy=[
  'camera','microphone','geolocation','display-capture','clipboard-read',
  'clipboard-write','fullscreen','payment','usb','serial','hid','web-share',
  'publickey-credentials-get','autoplay','picture-in-picture'
 ].map(feature=>feature+" 'none'").join('; ');
 const config=()=>typeof state==='undefined'?null:state;
 function supported(){
  const s=config();
  return !!(s?.desktop===true&&!s.phone&&s.live_surface===true&&
   Array.isArray(s.live_origins)&&s.live_origins.length&&window.isSecureContext&&
   typeof HTMLIFrameElement!=='undefined'&&'credentialless' in HTMLIFrameElement.prototype);
 }
 function url(input){
  // Exact origins are supplied by the desktop and mirrored in its CSP.
  // Query strings and opaque fragments may be signed links or access grants.
  if(!supported()||typeof input!=='string'||input.length>2048||
    !/^https:\/\/[a-z0-9.-]+(?::443)?(?:[\/#]|$)/i.test(input)||
    /[\u0000-\u0020\u007f\\?]/.test(input))return null;
  let target;
  try{target=new URL(input)}catch{return null}
  const host=target.hostname;
  if(target.protocol!=='https:'||target.port||target.username||target.password||
     target.origin===location.origin||!config().live_origins.includes(target.origin)||
     !host.includes('.')||host.endsWith('.')||/^[0-9.]+$/.test(host)||
     /\.(?:localhost|localdomain|local|invalid|onion|internal|lan|home|arpa|private|test|example)$/.test(host)||
     target.hash&&!/^#[\w.:~-]{1,128}$/.test(target.hash))return null;
  return target.href;
 }
 const usedClicks=new WeakSet();
 function authorize(input,event){
  if(!supported())throw Error('Live view is unavailable in this browser. Use Reader.');
  if(!(event instanceof Event)||event.type!=='click'||!event.isTrusted||usedClicks.has(event)||
     (navigator.userActivation&&!navigator.userActivation.isActive))
   throw Error('Select Live to open the page yourself.');
  const href=url(input);
  if(!href)throw Error('Use Reader for this address. Live accepts approved public pages without query strings.');
  usedClicks.add(event);
  return href;
 }
 function validHost(host){
  if(!host?.isConnected||host.ownerDocument!==document)throw Error('Reopen the browser panel.');
 }
 const views=new WeakMap();
 function open(container,input,event){
  const href=authorize(input,event);
  validHost(container);
  const frame=document.createElement('iframe');
  frame.className='merit-live-frame';
  frame.title='Live page from '+new URL(href).hostname;
  frame.setAttribute('sandbox','allow-scripts');
  frame.setAttribute('allow',featurePolicy);
  frame.setAttribute('referrerpolicy','no-referrer');
  frame.credentialless=true;
  if(frame.credentialless!==true)throw Error('Isolated frames unavailable. Use Reader.');
  let closed=false;
  function close(){
   if(closed)return;
   closed=true;
   window.removeEventListener('pagehide',close);
   if(views.get(container)===view)views.delete(container);
   frame.remove();
  }
  function check(){
   if(closed||frame.parentNode!==container||views.get(container)!==view)
    throw Error('This live view is closed. Select Live again.');
   validHost(container);
  }
  function reload(click){
   check();
   // The original address is the only known address. Never infer the URL
   // from a cross-origin frame's load event or from a posted message.
   frame.src=authorize(href,click);
  }
  function move(next){
   check();
   validHost(next);
   if(next===container)return;
   if(!url(href)||typeof next.moveBefore!=='function'||next.childNodes.length)
    throw Error('Keep this panel open or select Live again in the new view.');
   next.moveBefore(frame,null);
   views.delete(container);
   container=next;
   views.set(container,view);
  }
  const view=Object.freeze({frame,close,reload,move});
  views.get(container)?.close();
  frame.src=href;
  container.replaceChildren(frame);
  views.set(container,view);
  window.addEventListener('pagehide',close,{once:true});
  return view;
 }
 window.MeritLiveSurface=Object.freeze({supported,url,open});
})();
