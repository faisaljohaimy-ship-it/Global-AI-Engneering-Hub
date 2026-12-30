// SPDX-License-Identifier: MIT
// Bounded, event-driven UI recipes for the existing hub-motion.play runtime.
// No scheduler, DOM writes, audio capture, external engine or network calls.
const definitions = [
  ['adaptive-ai-orb', 'Show the actual assistant activity state.', 'عرض حالة نشاط المساعد الفعلية.'],
  ['holographic-assembly', 'Reveal the ordered assembly of a verified interface component.', 'إظهار تجميع مكوّن واجهة محقّق بالترتيب.'],
  ['neural-agent-flow', 'Show reported agent progress without inventing approval.', 'عرض تقدّم الوكيل المبلّغ عنه دون اختلاق اعتماد.'],
  ['liquid-glass-morph', 'Show a panel changing between actual interface states.', 'عرض تحوّل اللوحة بين حالات واجهة فعلية.'],
  ['intelligent-streaming', 'Display received text without simulated typing or unwanted scrolling.', 'عرض النص الوارد دون كتابة مصطنعة أو تمرير غير مطلوب.'],
  ['spatial-depth', 'Distinguish selected and background interface planes.', 'تمييز مستويات الواجهة المحددة والخلفية.'],
  ['voice-waveform', 'Show amplitude from supplied real audio samples.', 'عرض سعة الإشارة من عينات صوتية فعلية مقدّمة.'],
  ['quantum-particles', 'Illustrate reported data transfer, not quantum computation.', 'تمثيل نقل البيانات المبلّغ عنه لا الحوسبة الكمية.'],
  ['smart-layout-transition', 'Preserve visual continuity during a real layout change.', 'حفظ الاستمرارية البصرية عند تغيّر التخطيط فعليًا.'],
  ['adaptive-motion-engine', 'Bound animation work to the current accessibility and device policy.', 'ضبط عمل الحركة وفق سياسة إمكانية الوصول والجهاز الحالية.'],
];
export const motionDefinitions = Object.freeze(definitions.map(([id,en,ar]) =>
  Object.freeze({id, meaning:Object.freeze({en,ar})})));
const ids = new Set(motionDefinitions.map(x => x.id));
const finite = (x,min,max) => typeof x === 'number' && Number.isFinite(x) && x >= min && x <= max;
const check = (ok,message) => { if (!ok) throw new RangeError(message); };
const n = (x) => Number(x.toFixed(4)).toString();
const transform = (x=0,y=0,sx=1,sy=sx) => `translateX(${n(x)}px) translateY(${n(y)}px) scaleX(${n(sx)}) scaleY(${n(sy)})`;
const frame = (offset,x,y,s,opacity=1) => ({offset,transform:transform(x,y,s),opacity});
function spec(id,frames,policy,duration=240,rtl=false) {
  const {offset,...final} = frames.at(-1);
  return {schema_version:1,id,duration_ms:Math.min(duration,policy.durationCap),
    easing:'ease-out',rtl_mirror:rtl,keyframes:frames,reduced_motion:final};
}
export function motionPolicy({reducedMotion=false,hidden=false,lowPower=false,direction='ltr'}={}) {
  check([reducedMotion,hidden,lowPower].every(x=>typeof x==='boolean') && ['ltr','rtl'].includes(direction),'invalid motion policy');
  return {reducedMotion:reducedMotion||hidden,hidden,direction,
    detail:reducedMotion||hidden?0:lowPower?4:12,durationCap:lowPower?180:500,
    continuous:false};
}
function progress(value) {check(finite(value,0,1),'invalid progress');return value;}
function rectangle(r) {check(r && finite(r.x,-100000,100000) && finite(r.y,-100000,100000) && finite(r.width,1,100000) && finite(r.height,1,100000),'invalid rectangle');return r;}
export function motionPlan(id,input={},options={}) {
  check(ids.has(id) && input && typeof input==='object','unknown motion or input');
  const policy=motionPolicy(options);
  let frames=null,data={},duration=240,mirror=false;
  switch(id) {
    case 'adaptive-ai-orb': {
      const states={idle:1,listening:1.04,thinking:1.08,speaking:1.06,blocked:0.94};
      check(typeof input.phase==='string'&&Object.hasOwn(states,input.phase),'invalid assistant state');
      const s=states[input.phase];data={phase:input.phase};
      frames=[frame(0,0,0,1),frame(.5,0,0,s),frame(1,0,0,1)];break;
    }
    case 'holographic-assembly': {
      check(Number.isInteger(input.index)&&input.index>=0&&input.index<16,'invalid assembly item');
      const x=(input.index%4-1.5)*12,y=(Math.floor(input.index/4)-1.5)*12;
      data={index:input.index,delayMs:policy.reducedMotion?0:input.index*(policy.detail===4?8:16)};
      frames=[frame(0,x,y,.92,0),frame(1,0,0,1,1)];mirror=true;duration=320;break;
    }
    case 'neural-agent-flow': {
      check(['queued','running','review','done','blocked'].includes(input.phase),'invalid task state');
      const p=progress(input.progress);data={phase:input.phase,progress:p};
      frames=[frame(0,0,0,.98,.7),frame(1,0,0,1,1)];break;
    }
    case 'liquid-glass-morph': {
      check(typeof input.expanded==='boolean','invalid panel state');data={expanded:input.expanded};
      frames=[frame(0,0,0,input.expanded ? .97 : 1,.86),frame(1,0,0,1,1)];break;
    }
    case 'intelligent-streaming': {
      check(typeof input.previous==='string'&&typeof input.next==='string'&&input.previous.length<=262144&&input.next.length<=262144&&typeof input.nearBottom==='boolean','invalid stream');
      data={text:input.next,appendOnly:input.next.startsWith(input.previous),scrollToEnd:input.nearBottom&&!policy.hidden};break;
    }
    case 'spatial-depth': {
      const depth=progress(input.depth);data={depth};
      frames=[frame(0,0,0,1),frame(1,0,-8*depth,1-.04*depth)];break;
    }
    case 'voice-waveform': {
      const a=input.samples;check(Array.isArray(a)&&a.length<=4096&&Array.from(a).every(x=>finite(x,-1,1)),'invalid audio samples');
      const count=Math.min(a.length,policy.detail||4),bars=[];
      for(let i=0;i<count;i++){const start=Math.floor(i*a.length/count),end=Math.floor((i+1)*a.length/count);let peak=0;for(let j=start;j<end;j++)peak=Math.max(peak,Math.abs(a[j]));bars.push(peak);}
      data={bars};break;
    }
    case 'quantum-particles': {
      const from=progress(input.previousProgress),to=progress(input.progress);check(to>=from,'transfer progress regressed');data={progress:to,particleCount:policy.detail};
      frames=[frame(0,from*24,0,1),frame(1,to*24,0,1)];mirror=true;break;
    }
    case 'smart-layout-transition': {
      const a=rectangle(input.from),b=rectangle(input.to),dx=a.x-b.x,dy=a.y-b.y,sx=a.width/b.width,sy=a.height/b.height;
      data={canAnimate:Math.abs(dx)<=4096&&Math.abs(dy)<=4096&&finite(sx,.05,20)&&finite(sy,.05,20)};
      if(data.canAnimate)frames=[{offset:0,transform:transform(dx,dy,sx,sy),opacity:1},frame(1,0,0,1)];break;
    }
    case 'adaptive-motion-engine': data={...policy};break;
  }
  return {id,policy,data,spec:frames?spec(id,frames,policy,duration,mirror):null,
    play:!!frames&&!policy.reducedMotion&&!policy.hidden,hostExecutionVerified:false};
}

/** Connect an owned element to the existing hub-motion.play; no second renderer or loop. */
export function createStateMotionController({id,target,play,renderData=()=>{}}) {
  check(ids.has(id)&&target&&typeof target==='object'&&typeof play==='function'&&typeof renderData==='function','invalid controller');
  const document=target.ownerDocument;
  const media=document?.defaultView?.matchMedia?.('(prefers-reduced-motion: reduce)');
  let active=null,closed=false,lastStatic=null,generation=0;
  function stop(){
    const previous=active;active=null;
    previous?.cancel();
  }
  function apply(plan){
    const current=++generation;
    stop();
    if(closed||current!==generation)return;
    // The host owns text, audio, progress, and layout. Never generate them here.
    renderData(plan.data,plan.policy);
    if(!closed&&current===generation&&plan.spec){
      const result=play(target,plan.spec,{direction:plan.policy.direction,
        reducedMotion:!plan.play,delay:plan.data.delayMs||0});
      check(result===null||typeof result?.cancel==='function','invalid playback handle');
      if(closed||current!==generation){if(result&&result!==active)result.cancel();}
      else active=result;
    }
  }
  function suspend(){
    if(closed||!lastStatic)return;
    const hidden=document?.hidden===true;
    if(!hidden&&media?.matches!==true)return;
    const plan=hidden?lastStatic.hidden:lastStatic.reduced;
    if(lastStatic.applied===plan)return;
    lastStatic.applied=plan;
    apply(plan);
  }
  const modernMedia=typeof media?.addEventListener==='function'&&typeof media?.removeEventListener==='function';
  const legacyMedia=!modernMedia&&typeof media?.addListener==='function'&&typeof media?.removeListener==='function';
  if(modernMedia)media.addEventListener('change',suspend);
  if(legacyMedia)media.addListener(suspend);
  const visibilityEvents=typeof document?.addEventListener==='function'&&typeof document?.removeEventListener==='function';
  if(visibilityEvents)document.addEventListener('visibilitychange',suspend);
  return Object.freeze({
    update(input,options={}) {
      check(!closed,'controller disposed');
      const requested=motionPolicy(options);
      const hidden=requested.hidden||document?.hidden===true;
      const policy={...options,hidden,reducedMotion:requested.reducedMotion||media?.matches===true};
      const plan=motionPlan(id,input,policy);
      const reduced=hidden?null:policy.reducedMotion?plan:motionPlan(id,input,{...policy,reducedMotion:true});
      const hiddenPlan=hidden?plan:motionPlan(id,input,{...policy,hidden:true,reducedMotion:true});
      lastStatic={reduced:reduced??hiddenPlan,hidden:hiddenPlan,applied:plan===reduced||plan===hiddenPlan?plan:null};
      apply(plan);
      return plan;
    },
    dispose(){
      if(closed)return;
      closed=true;lastStatic=null;generation++;
      if(modernMedia)media.removeEventListener('change',suspend);
      if(legacyMedia)media.removeListener(suspend);
      if(visibilityEvents)document.removeEventListener('visibilitychange',suspend);
      stop();
    }
  });
}
