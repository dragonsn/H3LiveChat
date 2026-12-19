'use strict';
// Local preview and nonce-requested JPEGs only. Never attach camera tracks to a PC.
class FaceCamera {
  constructor(status, unavailable, ui={}) {
    this.status=status;this.stream=null;this.channel=null;this.version=0;this.encoding=false;this.busy=false;
    this.unavailable=unavailable;this.ui=ui;this.devices=[];this.timer=null;this.lastSample=-Infinity;
    this.video=document.createElement('video');this.video.muted=true;this.video.playsInline=true;
    this.canvas=document.createElement('canvas');
    this.deviceChanged=()=>this.enumerate().catch(()=>{});
  }
  changed() {this.ui.changed?.(this);}
  report(reason,details={}) {this.ui.diagnostic?.({event:'face_camera',reason,...details});}
  async enumerate() {
    try {
      if(navigator.mediaDevices.enumerateDevices)this.devices=(await navigator.mediaDevices.enumerateDevices()).filter(d=>d.kind==='videoinput');
    } catch(error) {this.devices=[];this.report('device_enumeration_failed',{error_name:error.name});}
    this.changed();return this.devices;
  }
  front(d) {return /front|前置|\buser\b|facetime/i.test((d?.label||'')+' '+(d?.deviceId||''));}
  rear(d) {return /back|rear|后置|environment/i.test((d?.label||'')+' '+(d?.deviceId||''));}
  release() {
    clearInterval(this.timer);this.timer=null;
    this.stream?.getTracks().forEach(t=>{t.onended=null;t.stop();});this.stream=null;this.video.srcObject=null;
    this.ui.preview?.getContext('2d').clearRect(0,0,120,90);
  }
  async open(video,version) {
    const stream=await navigator.mediaDevices.getUserMedia({audio:false,video:{width:{ideal:640},height:{ideal:480},frameRate:{ideal:5,max:5},...video}});
    if(version!==this.version){stream.getTracks().forEach(t=>t.stop());return false;}
    this.stream=stream;this.video.srcObject=stream;await this.video.play();
    if(version!==this.version)return false;
    stream.getVideoTracks()[0].onended=()=>this.disable();return true;
  }
  async enable() {
    if(this.busy||this.stream)return;
    const version=++this.version;this.busy=true;this.changed();
    try {
      if(!window.isSecureContext||!navigator.mediaDevices?.getUserMedia)throw Error('secure_context_required');
      if(!await this.open({facingMode:'user'},version))return;
      await this.enumerate();if(version!==this.version)return;
      const settings=this.stream.getVideoTracks()[0].getSettings?.()||{},current=this.devices.find(d=>d.deviceId===settings.deviceId);
      const front=this.devices.find(d=>this.front(d)),wrong=settings.facingMode==='environment'||this.rear(current);
      const target=front&&front.deviceId!==settings.deviceId?front:(!settings.facingMode&&!front&&!wrong?this.devices[0]:null);
      // Labels become available after permission. Correct phones ignoring the initial preference.
      if(wrong||target&&target.deviceId!==settings.deviceId){
        this.release();
        if(!await this.open(target?{deviceId:{exact:target.deviceId}}:{facingMode:{exact:'user'}},version))return;
        const actual=this.stream.getVideoTracks()[0].getSettings?.()||{};
        if(actual.facingMode==='environment'||this.rear(this.devices.find(d=>d.deviceId===actual.deviceId)))throw Error('front_camera_unavailable');
        this.report('front_camera_corrected');
      }
      navigator.mediaDevices.addEventListener?.('devicechange',this.deviceChanged);
      this.preview();this.status('本地预览');this.report('enabled',this.settings());
    } catch(error) {if(version===this.version){
      this.disable();
      const hint=error.message==='secure_context_required'?'摄像头需要受信任的 HTTPS 地址（电脑也可用 localhost）。':error.name==='NotAllowedError'?'摄像头权限未允许，可点按钮重试；通话正常':
        error.name==='NotFoundError'?'未找到摄像头，可接入后重试；通话正常':
        error.message==='front_camera_unavailable'?'未能打开前置摄像头，可点按钮重试；通话正常':'摄像头不可用，可点按钮重试；通话正常';
      this.status(hint);this.report('camera_unavailable',{error_name:error.name});
    }}
    finally {if(version===this.version){this.busy=false;this.changed();}}
  }
  settings() {
    const s=this.stream?.getVideoTracks()[0].getSettings?.()||{};
    return {width:s.width,height:s.height,facing_mode:s.facingMode||'unspecified',preview_fps:4,rtp_camera_tracks:0};
  }
  preview() {
    clearInterval(this.timer);
    const draw=()=>{
      if(document.hidden||!this.stream||this.video.readyState<2)return;
      const c=this.ui.preview,w=this.video.videoWidth,h=this.video.videoHeight;if(!c||!w||!h)return;
      const ctx=c.getContext('2d'),scale=Math.min(c.width/w,c.height/h);
      ctx.clearRect(0,0,c.width,c.height);ctx.drawImage(this.video,(c.width-w*scale)/2,(c.height-h*scale)/2,w*scale,h*scale);
    };
    draw();this.timer=setInterval(draw,250);this.changed();
  }
  async switchCamera() {
    if(this.busy||!this.stream||this.devices.length<2)return;
    const settings=this.stream.getVideoTracks()[0].getSettings?.()||{},previous=settings.deviceId,version=++this.version;
    this.busy=true;this.unavailable?.();this.status('正在切换摄像头…');this.changed();
    try {
      await this.enumerate();if(version!==this.version)return;
      const index=this.devices.findIndex(d=>d.deviceId===previous);
      const opposite=this.devices.find(d=>d.deviceId!==previous&&(settings.facingMode==='environment'||this.rear(this.devices[index])?this.front(d):this.rear(d)));
      const next=opposite||this.devices[(index+1)%this.devices.length];
      if(!next||next.deviceId===previous){this.status('本地预览');return;}
      // Release only camera: phones often cannot open both lenses together.
      this.release();
      try {if(!await this.open({deviceId:{exact:next.deviceId}},version))return;}
      catch(error) {
        if(version!==this.version)return;this.release();
        if(!previous||!await this.open({deviceId:{exact:previous}},version))throw error;
        this.preview();this.status('切换失败，已恢复原摄像头');this.report('switch_failed',{error_name:error.name});return;
      }
      this.preview();this.status('本地预览');this.report('switched',this.settings());
    } catch(error) {if(version===this.version){this.disable();this.status('摄像头不可用，继续正常通话');this.report('switch_failed',{error_name:error.name});}}
    finally {if(version===this.version){this.busy=false;this.changed();}}
  }
  disable() {
    this.version++;this.busy=false;this.release();this.devices=[];
    navigator.mediaDevices?.removeEventListener?.('devicechange',this.deviceChanged);
    this.status(this.knownName?'摄像头未开，本通仍识别为'+this.knownName:'摄像头未开');this.changed();this.unavailable?.();
  }
  identity(data) {
    const reasons={no_face:'没看到脸，凑近点/调下角度',low_confidence:'光线暗了点/角度偏了',poor_light:'光线暗了点/角度偏了',
      face_too_small:'脸有点远，凑近点',multiple_faces:'看到多人，请一个人入镜',blurred:'画面有点糊，请稳住摄像头',
      pending:'身份待定，正在确认下一帧',confirming:'身份待定，正在确认下一帧',inconsistent:'本轮身份不确定，请保持角度',sampling:'本地预览',
      low_resolution:'画面不够清楚，请换个摄像头',empty_registry:'尚未登记人脸',
      camera_unavailable:'摄像头暂不可用',member_unavailable:'成员信息不可用，使用中性称呼',
      sample_too_large:'画面暂未送达，请再说一句',sample_timeout:'画面暂未送达，请再说一句'};
    const known=data.identity!=='unknown'&&data.name;
    this.knownName=known?data.name:'';
    const hint=reasons[data.reason]||'暂时无法识别，请再试一次';
    this.status(known?'已识别：'+data.name+(data.address?'（'+data.address+'）':'')+
      (data.state==='held'?'；称呼保持，'+hint:''):hint);
  }
  attach(channel) {
    if(channel===this.channel)return;
    this.channel=channel;
    this.knownName='';
    this.status(channel?'本通身份未确认，本地预览':'本通已结束，身份已清除');
  }
  async sample(request) {
    const channel=this.channel,version=this.version;
    if(!this.stream||this.busy||this.encoding||channel?.readyState!=='open'||document.hidden)return;
    if(!/^[0-9a-f]{16}$/.test(request.request_id))return;
    const now=performance.now();if(now-this.lastSample<200)return;this.lastSample=now;
    const fail=(reason,details={})=>{if(version!==this.version)return;this.report(reason,details);this.ui.sampleError?.({type:'face_sample_error',request_id:request.request_id,reason,...details});};
    if(channel.bufferedAmount>0){fail('sample_backpressure');return;}
    this.encoding=true;
    try {
      const w=this.video.videoWidth,h=this.video.videoHeight;
      if(Math.max(w,h)<480){fail('low_resolution',{width:w,height:h});return;}
      const scale=Math.min(1,640/Math.max(w,h));
      this.canvas.width=Math.round(w*scale);this.canvas.height=Math.round(h*scale);
      this.canvas.getContext('2d').drawImage(this.video,0,0,this.canvas.width,this.canvas.height);
      const budget=Math.min(60000,Math.max(1000,Number(request.max_bytes)||12000));let blob;
      for(const quality of [.72,.55,.4]){blob=await new Promise(r=>this.canvas.toBlob(r,'image/jpeg',quality));if(version!==this.version)return;if(blob&&blob.size<=budget)break;}
      if(!blob||blob.size>budget){fail('sample_too_large',{frame_bytes:blob?.size,width:this.canvas.width,height:this.canvas.height});return;}
      const jpeg=new Uint8Array(await blob.arrayBuffer()),packet=new Uint8Array(16+jpeg.length);
      if(version!==this.version || channel!==this.channel || channel.readyState!=='open')return;
      if(channel.bufferedAmount>0){fail('sample_backpressure');return;}
      packet.set(new TextEncoder().encode(request.request_id));packet.set(jpeg,16);channel.send(packet.buffer);
      this.report('sample_sent',{width:this.canvas.width,height:this.canvas.height,frame_bytes:jpeg.length});
    } catch {fail('sample_encoding_failed');}
    finally {this.encoding=false;}
  }
}
window.FaceCamera=FaceCamera;
