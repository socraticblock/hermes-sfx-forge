// v1: two distinct, already-routed Web Audio buses; never captures a mic,
// estimates a background by subtraction, or rewires game audio.
const SR = 44100;
const modules = new WeakMap();
function check(value, message) { if (!value) throw new Error(message); }
function wav(samples) {
  const bytes = new Uint8Array(44 + samples.length * 2), view = new DataView(bytes.buffer);
  const tag = (at, s) => { for (const c of s) bytes[at++] = c.charCodeAt(0); };
  tag(0,"RIFF"); view.setUint32(4,bytes.length-8,true); tag(8,"WAVE"); tag(12,"fmt ");
  view.setUint32(16,16,true); view.setUint16(20,1,true); view.setUint16(22,1,true);
  view.setUint32(24,SR,true); view.setUint32(28,SR*2,true); view.setUint16(32,2,true);
  view.setUint16(34,16,true); tag(36,"data"); view.setUint32(40,samples.length*2,true);
  for (let i=0;i<samples.length;i++) view.setInt16(44+i*2,samples[i],true);
  return bytes;
}

export async function startSceneCapture({context, current, ambience, durationMs, label="Gameplay audition", leadMs=150}) {
  check(context?.state === "running" && context.audioWorklet,"Start game audio first; a running Web Audio context on localhost or HTTPS is required.");
  check(context.sampleRate === SR,"This capture adapter requires a 44100 Hz game AudioContext.");
  check(current && ambience && current !== ambience && [current,ambience].every(n=>n.context===context && n.numberOfOutputs>0),"Provide separate current-cue and cue-free ambient output buses in the same context.");
  check(Number.isInteger(durationMs) && durationMs>=500 && durationMs<=30000,"Capture duration must be 500–30000 ms.");
  check(typeof label==="string" && label.length>=1 && label.length<=120,"Invalid session label.");
  check(Number.isInteger(leadMs) && leadMs>=150 && leadMs<=1500,"Use an arm lead of 150–1500 ms.");
  if (!modules.has(context)) {
    modules.set(context,context.audioWorklet.addModule(new URL("./capture-worklet.mjs",import.meta.url)).catch(e=>{modules.delete(context);throw e;}));
  }
  await modules.get(context);
  const length=Math.round(durationMs*SR/1000), lead=Math.ceil(leadMs*SR/1000), events=[];
  let startTime,endTime;
  const tap=new AudioWorkletNode(context,"studio-scene-tap-v1",{numberOfInputs:2,numberOfOutputs:1,outputChannelCount:[1],
    channelCount:1,channelCountMode:"explicit",channelInterpretation:"speakers",processorOptions:{lead,length}});
  let active=true,timer,finish,fail,armed,armFailed;
  const ready=new Promise((resolve,reject)=>{armed=resolve;armFailed=reject;});
  const done=new Promise((resolve,reject)=>{finish=resolve;fail=reject;});
  function cleanup() {
    active=false;clearTimeout(timer);context.removeEventListener("statechange",state);
    // Never disconnect unrelated game routes.
    for (const [n,i] of [[current,0],[ambience,1]]) { try { n.disconnect(tap,0,i); } catch {} }
    tap.disconnect();tap.port.close();
  }
  function abort(reason) {if (active) {
    cleanup();
    const error=new Error(reason);
    if(startTime===undefined) armFailed(error); else fail(error);
  }}
  function state() {if (context.state!=="running") abort("Game audio was interrupted; discard the incomplete capture.");}
  tap.onprocessorerror=()=>abort("Capture processor failed; discard the incomplete capture.");
  tap.port.onmessage=({data})=>{
    if (!active) return;
    if (data.error) return abort(data.error);
    if (Number.isInteger(data.start)) {
      startTime=data.start/SR;endTime=(data.start+length)/SR;armed();return;
    }
    if (!events.some(e=>!e.silent)) return abort("No audible cue event was marked within the capture.");
    if (!data.peak[0]) return abort("Cue events were marked, but the current-cue bus was silent. Check its routing.");
    cleanup();
    finish({trace:{format:"sfx-studio-event-trace-v1",label,duration_ms:durationMs,events:events.sort((a,b)=>a.at_ms-b.at_ms)},
      referenceWav:wav(data.stems[0]),ambienceWav:wav(data.stems[1])});
  };
  try {
    current.connect(tap,0,0);ambience.connect(tap,0,1);tap.connect(context.destination);
    context.addEventListener("statechange",state);
    timer=setTimeout(()=>abort("Timed out waiting for browser audio; retry with the game audible."),durationMs+leadMs+6000);
  } catch (e) {cleanup();throw e;}
  const id = value=>typeof value==="string" && value===value.trim() && /^[a-z0-9][a-z0-9_-]{0,39}$/.test(value);
  const specs=new Map();
  function mark({when,cue,action,material,gait,gain=1,rate=1,priority="normal",silent=false}) {
    check(active,"Capture is no longer active.");
    check(Number.isFinite(when),"Use a scheduled AudioContext time in seconds.");
    if (when < startTime || when >= endTime) return false; // normal session boundary
    check(events.length<128,"Capture supports at most 128 events.");
    check(id(cue) && id(action) && (material==null || id(material)),"Invalid cue, action, or material ID.");
    check(gait==null || ["walk","run"].includes(gait),"Unknown gait.");
    check(["normal","important"].includes(priority) && typeof silent==="boolean","Invalid event priority or silence.");
    check(Number.isFinite(gain) && gain>=0 && gain<=2 && Number.isFinite(rate) && rate>=0.5 && rate<=2,"Unsupported gain or playback rate.");
    const spec=JSON.stringify([action,material??null,gait??null,silent]);
    check(specs.has(cue) ? specs.get(cue)===spec : specs.size<16,"Cue IDs must be consistent; at most 16 distinct cues.");
    specs.set(cue,spec);
    const at_ms=Math.min(durationMs-1,Math.round((when-startTime)*1000));
    events.push({at_ms,cue,action,...(material!=null?{material}:{}),...(gait!=null?{gait}:{}),gain,rate,priority,silent});
    return true;
  }
  await ready;
  return {startTime,endTime,mark,done};
}
