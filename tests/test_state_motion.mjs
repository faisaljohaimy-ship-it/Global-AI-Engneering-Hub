import test from 'node:test';
import assert from 'node:assert/strict';
import {motionDefinitions,motionPolicy,motionPlan,createStateMotionController} from '../motion-library/runtime/state-motion.mjs';
import {validateSpec,toKeyframes} from '../motion-library/runtime/hub-motion.mjs';
const fixtures={
  'adaptive-ai-orb':{phase:'thinking'},'holographic-assembly':{index:3},
  'neural-agent-flow':{phase:'review',progress:.6},'liquid-glass-morph':{expanded:true},
  'intelligent-streaming':{previous:'مر',next:'مرحبا',nearBottom:false},'spatial-depth':{depth:.5},
  'voice-waveform':{samples:[0,-.5,.8,0]},'quantum-particles':{previousProgress:.1,progress:.7},
  'smart-layout-transition':{from:{x:0,y:0,width:100,height:40},to:{x:30,y:50,width:200,height:80}},
  'adaptive-motion-engine':{},
};
test('ten unique bilingual purposeful definitions',()=>{
  assert.equal(motionDefinitions.length,10);assert.equal(new Set(motionDefinitions.map(x=>x.id)).size,10);
  for(const d of motionDefinitions){assert.ok(d.meaning.en.length>=12);assert.match(d.meaning.ar,/\p{Script=Arabic}/u);}
});
for(const [id,input] of Object.entries(fixtures))test(`deterministic bounded recipe: ${id}`,()=>{
  const a=motionPlan(id,input),b=motionPlan(id,input);assert.deepEqual(a,b);assert.equal(a.hostExecutionVerified,false);
  if(a.spec){assert.equal(a.spec.schema_version,1);assert.equal(a.spec.keyframes[0].offset,0);assert.equal(a.spec.keyframes.at(-1).offset,1);assert.ok(a.spec.duration_ms<=500);assert.equal(a.spec.reduced_motion.transform,a.spec.keyframes.at(-1).transform);}
  const reduced=motionPlan(id,input,{reducedMotion:true,direction:'rtl'});assert.equal(reduced.play,false);
});
test('stream preserves text and does not scroll against reader',()=>{const p=motionPlan('intelligent-streaming',fixtures['intelligent-streaming']);assert.equal(p.data.text,'مرحبا');assert.equal(p.data.appendOnly,true);assert.equal(p.data.scrollToEnd,false);});
test('real amplitudes, silence and low power',()=>{assert.deepEqual(motionPlan('voice-waveform',fixtures['voice-waveform']).data.bars,[0,.5,.8,0]);assert.deepEqual(motionPlan('voice-waveform',{samples:[0,0]}).data.bars,[0,0]);assert.equal(motionPolicy({lowPower:true}).detail,4);assert.equal(motionPolicy({hidden:true}).continuous,false);});
test('layout inverse and motion direction are explicit',()=>{const p=motionPlan('smart-layout-transition',fixtures['smart-layout-transition']);assert.equal(p.spec.keyframes[0].transform,'translateX(-30px) translateY(-50px) scaleX(0.5) scaleY(0.5)');assert.equal(p.spec.rtl_mirror,false);assert.equal(motionPlan('holographic-assembly',{index:1},{direction:'rtl'}).spec.rtl_mirror,true);});
test('invalid state, oversize audio and regressions fail closed',()=>{for(const [id,input] of [['unknown',{}],['adaptive-ai-orb',{phase:'invented'}],['voice-waveform',{samples:Array(4097).fill(0)}],['voice-waveform',{samples:Array(3)}],['quantum-particles',{previousProgress:.9,progress:.2}],['spatial-depth',{depth:NaN}]])assert.throws(()=>motionPlan(id,input));assert.throws(()=>motionPolicy({direction:'invalid'}));});

test('controller delegates to the shared player and cancels replaced or disposed motion',()=>{
  const target={},calls=[],cancelled=[];
  const controller=createStateMotionController({id:'holographic-assembly',target,
    play:(node,spec,options)=>{assert.equal(node,target);calls.push({spec,options});return options.reducedMotion?null:{cancel:()=>cancelled.push(spec.id)};}});
  controller.update({index:2});controller.update({index:3},{direction:'rtl'});
  assert.equal(calls.length,2);assert.equal(cancelled.length,1);assert.equal(calls[1].options.direction,'rtl');
  controller.update({index:0},{hidden:true});assert.equal(cancelled.length,2);assert.equal(calls[2].options.reducedMotion,true);
  controller.dispose();assert.throws(()=>controller.update({index:1}));
});
test('stream and voice state are passed to the owning UI, not an animation loop',()=>{
  for(const id of ['intelligent-streaming','voice-waveform','adaptive-motion-engine']){
    let actual=null;const controller=createStateMotionController({id,target:{},play:()=>assert.fail('no visual loop'),renderData:data=>{actual=data;}});
    const result=controller.update(fixtures[id]);assert.deepEqual(actual,result.data);controller.dispose();
  }
});

test('controller honors system reduced motion and hidden documents without explicit flags',()=>{
  for(const [hidden,reduce] of [[true,false],[false,true]]){
    const target={ownerDocument:{hidden,defaultView:{matchMedia:()=>({matches:reduce})}}};
    const controller=createStateMotionController({id:'adaptive-ai-orb',target,play:(node,spec,options)=>{
      assert.equal(options.reducedMotion,true);return null;
    }});
    assert.equal(controller.update({phase:'thinking'}).play,false);controller.dispose();
  }
});

test('all visual recipes are valid specifications for the pinned shared runtime',()=>{
  let count=0;
  for(const [id,input] of Object.entries(fixtures)){
    const plan=motionPlan(id,input);if(!plan.spec)continue;
    assert.equal(validateSpec(plan.spec),plan.spec);
    assert.equal(toKeyframes(plan.spec).length,plan.spec.keyframes.length);
    count++;
  }
  assert.equal(count,7);
});
test('RTL uses the existing runtime mirror without reversing physical layout deltas',()=>{
  const assembly=motionPlan('holographic-assembly',{index:3}).spec;
  assert.match(toKeyframes(assembly,{mirror:false})[0].transform,/translateX\(18px\)/);
  assert.match(toKeyframes(assembly,{mirror:true})[0].transform,/translateX\(-18px\)/);
  const layout=motionPlan('smart-layout-transition',fixtures['smart-layout-transition']).spec;
  assert.equal(toKeyframes(layout,{mirror:true})[0].transform,toKeyframes(layout,{mirror:false})[0].transform);
});

test('motion policy changes stop active playback immediately without replay or listener leaks',()=>{
  class ReducedPreference extends EventTarget {
    matches=false;
    change(value){this.matches=value;this.dispatchEvent(new Event('change'));}
  }
  class DocumentVisibility extends EventTarget {
    hidden=false;
    change(value){this.hidden=value;this.dispatchEvent(new Event('visibilitychange'));}
  }
  const preference=new ReducedPreference(), ownerDocument=new DocumentVisibility();
  ownerDocument.defaultView={matchMedia:()=>preference};
  const played=[];const rendered=[];let cancelled=0;
  const controller=createStateMotionController({id:'adaptive-ai-orb',target:{ownerDocument},
    play:(node,spec,options)=>{
      played.push({spec,options});
      return options.reducedMotion?null:{cancel(){cancelled++;}};
    },renderData:(data,policy)=>rendered.push(policy)});
  controller.update({phase:'thinking'});
  preference.change(true);
  assert.equal(cancelled,1);
  assert.equal(played.at(-1).options.reducedMotion,true);
  assert.equal(rendered.at(-1).reducedMotion,true);
  preference.change(false);
  assert.equal(played.length,2,'do not restart on resume without a fresh state');
  controller.update({phase:'thinking'});
  ownerDocument.change(true);
  assert.equal(cancelled,2);
  assert.equal(rendered.at(-1).hidden,true);
  ownerDocument.change(false);
  assert.equal(played.length,4,'do not restart when visible');
  controller.dispose();
  preference.change(true);
  ownerDocument.change(true);
  assert.equal(played.length,4);
});

test('re-entrant host callbacks never leave an animation on a disposed controller',()=>{
  let fromRender, played=0;
  fromRender=createStateMotionController({id:'adaptive-ai-orb',target:{},
    play(){played++;return null;},renderData(){fromRender.dispose();}});
  fromRender.update({phase:'thinking'});
  assert.equal(played,0,'disposal during render must prevent playback');

  let fromPlay,cancelled=0;
  fromPlay=createStateMotionController({id:'adaptive-ai-orb',target:{},
    play(){fromPlay.dispose();return {cancel(){cancelled++;}};}});
  fromPlay.update({phase:'thinking'});
  assert.equal(cancelled,1,'dispose must cancel the in-flight playback handle');
});

test('re-entrant update keeps only the newest animation',()=>{
  let controller;const played=[];const cancelled=[];
  controller=createStateMotionController({id:'adaptive-ai-orb',target:{},
    play(){
      const run=played.length+1;played.push(run);
      if(run===1)controller.update({phase:'speaking'});
      return {cancel(){cancelled.push(run);}};
    }});
  controller.update({phase:'thinking'});
  assert.deepEqual(cancelled,[1]);
  controller.dispose();
  assert.deepEqual(cancelled,[1,2]);
});
