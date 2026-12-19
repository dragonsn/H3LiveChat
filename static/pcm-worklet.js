class PCM extends AudioWorkletProcessor {
 constructor(){super();this.a=[];this.enabled=false;this.epoch=0;this.port.onmessage=({data})=>{this.enabled=!!data.enabled;this.epoch=data.epoch;this.a=[]}}
 process(inputs){
  const x=inputs[0]?.[0];if(!this.enabled){this.a=[];return true}
  if(x){this.a.push(...x);const n=Math.round(sampleRate/10);while(this.a.length>=n){
   const block=this.a.splice(0,n),out=new Int16Array(1600);
   // Average each source interval before decimation; 32 KB/s instead of 192 KB/s.
   for(let i=0;i<1600;i++){let sum=0;const a=Math.floor(i*n/1600),b=Math.max(a+1,Math.floor((i+1)*n/1600));for(let j=a;j<b;j++)sum+=block[j];out[i]=Math.round(Math.max(-1,Math.min(1,sum/(b-a)))*32767)}
   this.port.postMessage({type:'level',epoch:this.epoch,rms:Math.sqrt(block.reduce((s,x)=>s+x*x,0)/n),context_time:currentTime});
   this.port.postMessage({type:'pcm',epoch:this.epoch,buffer:out.buffer},[out.buffer]);
  }}return true;
 }
}
registerProcessor('pcm',PCM);
