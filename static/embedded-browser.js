'use strict';
(() => {
  const box=document.getElementById('embeddedBrowserHint');
  const label=document.getElementById('embeddedBrowserName');
  const result=document.getElementById('embeddedCopyResult');
  const button=document.getElementById('embeddedCopyLink');
  if(!box||!label||!result||!button)return;
  function detect(){
    const ua=navigator.userAgent||'';
    // Require a specific product marker and a matching in-app JavaScript bridge.
    // A browser UA alone, including QQBrowser, is not enough.
    if(/\bMicroMessenger\/[\d.]+/i.test(ua)&&typeof window.WeixinJSBridge?.invoke==='function')return '微信';
    if(/\bQQ\/[\d.]+/i.test(ua)&&typeof window.mqq?.invoke==='function')return 'QQ';
    return '';
  }
  function refresh(){
    const product=detect();
    box.hidden=!product;
    if(product)window.callUI.label(label,product);
  }
  refresh();
  document.addEventListener('WeixinJSBridgeReady',refresh);
  window.addEventListener('load',refresh,{once:true});
  window.setTimeout(refresh,1200);
  button.addEventListener('click',async()=>{
    const link=new URL(location.href);link.username='';link.password='';link.hash='';
    link.search='';
    try{
      if(!navigator.clipboard?.writeText)throw Error('clipboard unavailable');
      await navigator.clipboard.writeText(link.href);
      window.callUI.label(result,'链接已复制，请粘贴到 Chrome 或 Safari。');
    }catch{
      const field=document.getElementById('embeddedManualLink');
      field.hidden=false;field.value=link.href;field.focus();field.select();
      window.callUI.label(result,'请长按选中的链接，手动复制。');
    }
  });
})();
