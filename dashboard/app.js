const $ = id => document.getElementById(id);
let clips = [], selected = null, result = null, trackId = null, librarySignature = '', actionIndex = -2;
const video = $('video'), overlay = $('overlay'), timeline = $('timeline');
const colors = ['#88e8c2','#acd0ff','#f6cc89','#dfaefc','#ffb6b1'];
const time = seconds => { const value=Number.isFinite(seconds)?seconds:0; return `${String(Math.floor(value/60)).padStart(2,'0')}:${String(Math.floor(value%60)).padStart(2,'0')}.${Math.floor(value*10)%10}`; };
function element(tag, className, content) { const node = document.createElement(tag); node.className = className; if (content !== undefined) node.textContent = content; return node; }
function notice(message) { $('notice').textContent = message; $('notice').hidden = !message; }
async function api(path, options = {}) {
  const response = await fetch(`/api${path}`, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.message || 'The request failed. Refresh the page and try again.');
  return data;
}
async function health() {
  try {
    const status = await api('/health');
    $('connection').textContent = status.models_ready ? '● Models ready · CPU' : '○ Models need setup';
    if (!status.models_ready) notice('Model weights are missing. Run scripts/setup.ps1 before starting analysis.');
  } catch { $('connection').textContent = '○ Server unavailable'; }
}
function renderLibrary() {
  const signature = JSON.stringify(clips) + selected;
  if (signature === librarySignature) return;
  librarySignature = signature;
  $('clip-count').textContent = clips.length;
  $('clip-list').replaceChildren(...clips.map(clip => {
    const button = element('button', `clip-card${selected === clip.id ? ' selected' : ''}`);
    button.setAttribute('aria-pressed', selected === clip.id);
    button.title = clip.name;
    const body = element('span', '');
    body.append(element('strong','',clip.name),element('small','',clip.status === 'complete' ? `${time(clip.duration)} · ${clip.tracks} tracks` : `${clip.status}${clip.status === 'processing' ? ` · ${clip.progress}%` : ''}`));
    button.append(element('span','clip-icon','▷'),body);
    button.onclick = () => selectClip(clip.id);
    return button;
  }));
}
async function refresh() {
  try {
    clips = await api('/clips'); renderLibrary();
    if (selected) await renderSelected();
  } catch (error) { notice(error.message); }
}
async function selectClip(id) {
  selected = id; result = null; trackId = null; actionIndex = -2;
  video.pause(); video.removeAttribute('src'); video.load();
  $('video-wait').hidden = false;
  $('tracks').replaceChildren(element('p','hint','Tracks appear after analysis.'));
  $('actions').replaceChildren(element('p','hint','Scene labels appear after analysis.'));
  $('track-count').textContent = '0';
  $('class-filter').replaceChildren(new Option('All classes','all'));
  notice(''); draw(); renderLibrary();
  await renderSelected();
}
async function renderSelected() {
  const clip = clips.find(item => item.id === selected);
  if (!clip) return;
  $('empty').hidden = true; $('review').hidden = false;
  $('clip-title').textContent = clip.name;
  $('clip-subtitle').textContent = `${clip.source} · ${clip.duration ? time(clip.duration) : 'Preparing media'}`;
  $('source-badge').textContent = clip.source === 'Frigate recording' ? 'FRIGATE REPLAY' : 'LOCAL REPLAY';
  $('processing').hidden = clip.status === 'complete';
  $('process-stage').textContent = clip.status === 'failed' ? 'Analysis needs attention' : (clip.stage || clip.status);
  $('process-percent').textContent = clip.status === 'failed' ? '' : `${clip.progress}%`;
  $('progress').value = clip.progress; $('progress').hidden = clip.status === 'failed';
  $('process-help').textContent = clip.error?.message || 'Analysis runs locally. You can keep browsing while it finishes.';
  $('retry').hidden = clip.status !== 'failed';
  if (clip.duration && !video.getAttribute('src')) {
    video.src = `/api/clips/${clip.id}/video`;
    $('video-wait').hidden = true;
    $('video-meta').textContent = `${clip.width} × ${clip.height} · ${Math.round(clip.fps)} fps · Silent playback`;
  }
  if (clip.status === 'complete' && !result) {
    const loadingId = selected;
    const loaded = await api(`/clips/${loadingId}/results`);
    if (selected !== loadingId) return;
    result = loaded;
    const labels = [...new Set(result.tracks.map(track => track.label))].sort();
    $('class-filter').replaceChildren(new Option('All classes','all'), ...labels.map(label => new Option(label,label)));
    renderTracks(); draw();
  }
}
function matches(obj) { return obj.score >= Number($('confidence').value) / 100 && ($('class-filter').value === 'all' || obj.label === $('class-filter').value); }
function renderTracks() {
  const tracks = (result?.tracks || []).filter(matches);
  $('track-count').textContent = tracks.length;
  $('clear-selection').hidden = trackId === null;
  $('tracks').replaceChildren(...tracks.map(track => {
    const button = element('button', `track${trackId === track.id ? ' selected' : ''}`);
    button.setAttribute('aria-pressed',trackId === track.id);
    const top = element('div','track-top'), bottom = element('div','track-bottom');
    top.append(element('span','',track.label),element('span','track-id',`#${String(track.id).padStart(2,'0')}`));
    bottom.append(element('span','',`${time(track.first)} – ${time(track.last)}`),element('span','',`${Math.round(track.score*100)}% peak`));
    button.append(top,bottom);
    button.onclick = () => { trackId = track.id; video.currentTime = track.first; renderTracks(); draw(); };
    return button;
  }));
  if (!tracks.length) $('tracks').append(element('p','hint',result ? 'No objects meet this filter. Lower the score or choose another class.' : 'Tracks appear after analysis.'));
}
function sampleAt(timestamp) {
  if (!result?.samples.length) return null;
  let low=0, high=result.samples.length-1, found=-1;
  while(low<=high) { const mid=(low+high)>>1; if(result.samples[mid].time<=timestamp+0.001){found=mid;low=mid+1;}else high=mid-1; }
  if(found<0 || timestamp-result.samples[found].time>0.24) return null;
  return result.samples[found];
}
function draw() {
  const timestamp = video.currentTime || 0;
  const width=video.videoWidth || 1280, height=video.videoHeight || 720;
  if(overlay.width!==width || overlay.height!==height){overlay.width=width;overlay.height=height;}
  const ctx=overlay.getContext('2d'); ctx.clearRect(0,0,width,height);
  if($('boxes-toggle').checked) for(const obj of (sampleAt(timestamp)?.objects || []).filter(matches)) {
    if(trackId!==null && obj.track_id!==trackId) continue;
    const [x1,y1,x2,y2]=obj.box; const color=colors[(obj.track_id-1)%colors.length];
    const text=`${obj.label} #${obj.track_id}  ${Math.round(obj.score*100)}%`;
    const fontSize=Math.max(12,Math.round(width/68));
    ctx.strokeStyle=color;ctx.lineWidth=Math.max(2,width/600);ctx.strokeRect(x1*width,y1*height,(x2-x1)*width,(y2-y1)*height);
    ctx.font=`600 ${fontSize}px sans-serif`;
    const textWidth=ctx.measureText(text).width+12, labelX=Math.min(x1*width,width-textWidth), labelY=Math.max(fontSize+10,y1*height);
    ctx.fillStyle=color;ctx.fillRect(labelX,labelY-fontSize-10,textWidth,fontSize+10);ctx.fillStyle='#0c2018';ctx.fillText(text,labelX+6,labelY-6);
  }
  $('time-display').textContent=`${time(timestamp)} / ${time(video.duration)}`;
  $('seek').max=Number.isFinite(video.duration)?video.duration:1; $('seek').value=timestamp;
  drawTimeline(timestamp);
  const nextAction=result?.actions.findIndex(action=>timestamp>=action.start && timestamp<action.end) ?? -1;
  if(nextAction!==actionIndex) {
    actionIndex=nextAction;
    const predictions=nextAction>=0?result.actions[nextAction].predictions:[];
    $('actions').replaceChildren(...predictions.map(prediction=>{const chip=element('div','action-chip',prediction.label);chip.append(element('span','',`${Math.round(prediction.score*100)}%`));return chip;}));
    if(predictions.length && predictions[0].score<0.3) $('actions').prepend(element('p','uncertain-scene','No clear scene label. These predictions have low model scores.'));
    if(!predictions.length) $('actions').append(element('p','hint',result?'No full model window at this point in the clip.':'Scene labels appear after analysis.'));
  }
}
function drawTimeline(timestamp) {
  const width=timeline.clientWidth || 600;
  if(timeline.width!==width)timeline.width=width;
  const ctx=timeline.getContext('2d');ctx.clearRect(0,0,width,56);
  if(!result || !Number.isFinite(video.duration))return;
  const counts=result.samples.map(sample=>sample.objects.filter(obj=>matches(obj)&&(trackId===null||obj.track_id===trackId)).length);
  const max=Math.max(1,...counts);
  result.samples.forEach((sample,i)=>{const h=counts[i]/max*43;ctx.fillStyle=counts[i]?'#5caa8b':'#29343c';ctx.fillRect(sample.time/video.duration*width,50-h,Math.max(1,width/result.samples.length-1),Math.max(2,h));});
  ctx.fillStyle='#e6fff4';ctx.fillRect(timestamp/video.duration*width,1,1.5,54);
}
async function upload(file) {
  if(!file)return;
  if(file.size>150*1024*1024){notice('Choose a clip smaller than 150 MB.');return;}
  $('upload').disabled=true;notice('Uploading your clip…');
  try { const job=await api('/clips',{method:'POST',headers:{'Content-Type':'application/octet-stream','X-Filename':encodeURIComponent(file.name)},body:file});await refresh();await selectClip(job.id); }
  catch(error){notice(error.message);}finally{$('upload').disabled=false;$('file').value='';}
}
async function loadFrigate() {
  $('frigate-status').textContent='Reading your Frigate recordings…';$('frigate-list').replaceChildren();
  try {
    const events=await api('/frigate/events');
    $('frigate-status').textContent=events.length?`${events.length} recent recordings`:'No recorded clips are available.';
    $('frigate-list').replaceChildren(...events.map(event=>{
      const row=element('div','event-row'), body=element('div','');body.append(element('strong','',`${event.camera || 'Camera'} · ${event.label || 'Event'}`),element('small','',event.start_time?new Date(event.start_time*1000).toLocaleString():'Time unavailable'));
      const button=element('button','button quiet','Import clip');button.onclick=async()=>{button.disabled=true;try{const job=await api(`/frigate/events/${encodeURIComponent(event.id)}/import`,{method:'POST'});$('frigate-dialog').close();await refresh();await selectClip(job.id);}catch(error){$('frigate-status').textContent=error.message;}finally{button.disabled=false;}};row.append(body,button);return row;
    }));
  }catch(error){$('frigate-status').textContent=error.message;}
}
$('upload').onclick=$('empty-upload').onclick=()=>$('file').click();
$('file').onchange=()=>upload($('file').files[0]);
$('example').onclick=async()=>{ $('example').disabled=true;try{const job=await api('/example',{method:'POST'});await refresh();await selectClip(job.id);}catch(error){notice(error.message);}finally{$('example').disabled=false;} };
$('retry').onclick=async()=>{try{await api(`/clips/${selected}/retry`,{method:'POST'});await refresh();}catch(error){notice(error.message);}};
$('confidence').oninput=()=>{$('confidence-value').textContent=`${$('confidence').value}%`;renderTracks();draw();};
$('class-filter').onchange=()=>{trackId=null;renderTracks();draw();};
$('boxes-toggle').onchange=draw;
$('clear-selection').onclick=()=>{trackId=null;renderTracks();draw();};
$('seek').oninput=()=>{video.currentTime=Number($('seek').value);draw();};
video.addEventListener('loadedmetadata',()=>{$('player').style.aspectRatio=`${video.videoWidth}/${video.videoHeight}`;draw();});
['seeked','pause','timeupdate'].forEach(name=>video.addEventListener(name,draw));
video.addEventListener('error',()=>notice('Playback is unavailable. Wait for preparation to finish or retry the clip.'));
if(video.requestVideoFrameCallback){const frame=()=>{draw();video.requestVideoFrameCallback(frame);};video.requestVideoFrameCallback(frame);}
new ResizeObserver(()=>draw()).observe($('player'));
$('frigate-open').onclick=()=>{$('frigate-dialog').showModal();loadFrigate();};
$('frigate-close').onclick=()=>$('frigate-dialog').close();$('frigate-refresh').onclick=loadFrigate;
async function boot(){await health();await refresh();if(clips.length)await selectClip(clips[0].id);setInterval(refresh,2000);}
boot();
