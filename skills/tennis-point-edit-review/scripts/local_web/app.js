import { connect } from "./connection.js";
import { $, rate, length, layout, buttonIcon, exportSummary, answer, reviewStatus, ClipSelection, reviewExport, sourceWindowRange } from "./model.js";
import { Review } from "./review.js";
import { Timeline } from "./timeline.js";
import { Player } from "./player.js";
import { t, errorText, translate, getLocale, setLocale } from "./i18n.js";
import { initPanes } from "./view-state.js";
try { setLocale(localStorage.getItem('courtside-language') ?? (navigator.language.startsWith('zh') ? 'zh' : 'en')); } catch { setLocale('en'); }
translate();
document.documentElement.lang = getLocale() === 'zh' ? 'zh-CN' : 'en';
function languageButton() {
  $('coach-open').textContent = getLocale() === 'zh' ? '教练' : 'Coach';
  $('language').textContent = getLocale() === 'en' ? '中文' : 'EN';
  $('edit-project').setAttribute('aria-label',t('chooseProject'));
}
languageButton();
buttonIcon($('undo'), 'undo-2'); buttonIcon($('redo'), 'redo-2'); buttonIcon($('play'), 'play');
initPanes();
let workspace, session, switching = false;
const url = (path,role) => session.url(path,role);
const api = (path,data) => session.api(path,data);
let project, selectedClip, selectedOverlay, queue = Promise.resolve(), pending = 0, contextData;
let noticeState, noticeTimer, handoffValues;
let exportJob = {state: "idle"}, exportBusy = false, exportError = null, exportTimer;
let exportDefaults, pickerBusy = false;
let settingsBusy = false, settingsRequest = 0, settingsKey;
let clipSelection = new ClipSelection();
let timelineView = 'full', loaded = false;
let viewPositions = {};
const visibleLayout = () => layout(project, timelineView);
function renderNotice() {
  const node = $('notice');
  node.hidden = !noticeState;
  if (!noticeState) { node.replaceChildren(); return; }
  const {key, values} = noticeState;
  const params = Object.fromEntries(Object.entries(values).map(([k,v]) => [k, v instanceof Error ? errorText(v.message) : v]));
  node.textContent = key instanceof Error ? errorText(key.message) : t(key, params);
  if (key === 'exportComplete') {
    const link = document.createElement('a');
    link.href = url('/api/export'); link.download = exportJob.settings?.filename ?? 'edited.mp4'; link.textContent = t('downloadVideo');
    node.append(' · ', link);
  }
}
function notice(key, values = {}) {
  clearTimeout(noticeTimer);
  noticeState = key ? {key, values} : null;
  renderNotice();
  if (key) noticeTimer = setTimeout(() => { noticeState = null; renderNotice(); }, key === 'exportComplete' ? 30000 : 10000);
}
function saveState(key) { $('save-state').dataset.i18n = key; $('save-state').textContent = t(key); }
function projectStatus() { $('project-status').textContent = t(project.clips.some(c=>c.candidatePoint) ? 'projectCandidateStatus' : 'projectStatus', {count: new Set(project.clips.map(c => c.pointId).filter(Boolean)).size, revision: project.revision}); }
function handoffText() {
  if (handoffValues) $('handoff-text').value = t('handoffText', {...handoffValues, mode: t(handoffValues.mode)}) + '\n\n' + JSON.stringify(reviewExport(contextData).value, null, 2);
}
$('language').onclick = () => {
  setLocale(getLocale() === 'en' ? 'zh' : 'en');
  languageButton();
  try { localStorage.setItem('courtside-language', getLocale()); } catch { /* Language still changes in this session. */ }
  document.documentElement.lang = getLocale() === 'zh' ? 'zh-CN' : 'en';
  translate(); renderNotice(); handoffText();
  if (project) { review.localize(); timeline.render(); player.paint(); inspector(true); projectStatus(); selectionChanged(); }
};
const draftKey = () => "courtside-draft:" + (project.projectId ?? (workspace.projects.length>1?
  session.id:[project.review.source, project.review.ledgerRevision, project.title].join(":")));
function drafts() {
  try {
    return JSON.parse(localStorage.getItem(draftKey()) ?? "[]");
  } catch {
    return [];
  }
}
function storeDrafts(values) {
  try {
    if (values.length) localStorage.setItem(draftKey(), JSON.stringify(values));
    else localStorage.removeItem(draftKey());
    if (!values.length) $("recover-draft").hidden = true;
  } catch {
    notice("draftStorage");
  }
}
const review = new Review((pid) => {
  const c = visibleLayout().find((c2) => c2.pointId === pid);
  if (c) select(c.id);
  else notice("noClip");
}, save, event => {
  const clip=visibleLayout().find(c=>c.assetId===project.visionReview.assetId && c.inFrame<=event.frame && event.frame<c.outFrame);
  if (!clip) { notice('noClip'); return; }
  select(clip.id);
  if((event.playExample && event.motionExample) || (event.playTerminal && event.terminalWindow)) {
    const number=value=>{const [n,d=1]=String(value).split('/').map(Number);return n/d;},asset=project.assets.find(a=>a.id===clip.assetId),origin=number(asset.sourceMapping.originSeconds);
    const [lo,hi]=(event.playTerminal ? event.intervalSeconds : event.motionExample.intervalSeconds).map(s=>Math.round((number(s)-origin)*player.fps));
    const window=sourceWindowRange(visibleLayout(),clip.assetId,event.frame,lo,hi);
    if(window) player.seek(window.startFrame,true,window.endFrame);
  } else player.seek(clip.startFrame+event.frame-clip.inFrame);
  timeline.reveal(player.frame);
});
const timeline = new Timeline(url, (id, overlayId, event) => {
  if (event) {
    clipSelection.pick(visibleLayout().map(c => c.id), id, event, selectedClip);
    try { sessionStorage.setItem('courtside-selection:' + (project.projectId||session.id), JSON.stringify({ids:[...clipSelection.ids], anchor:clipSelection.anchor})); } catch { /* Selection still works in this page. */ }
    selectionChanged();
  }
  select(id, overlayId);
}, (frame) => {
  if (player.mode !== "edited") player.switchMode("edited");
  player.seek(frame);
}, save);
const player = new Player(url, (frame, clip, mode, linked, navigated) => {
  timeline.setFrame(mode === "edited" ? frame : clip.startFrame + Math.max(0, Math.min(length(clip) - 1, frame - clip.inFrame)));
  review.highlight(linked ? clip.pointId : null, {reveal: navigated});
  if (selectedClip !== clip.id) {
    selectedClip = clip.id;
    selectedOverlay = null;
    inspector();
  }
  if (!clipSelection.explicit && !clipSelection.ids.has(clip.id)) { clipSelection.focus(clip.id); selectionChanged(); }
  timeline.highlight(selectedClip, selectedOverlay, clipSelection.ids);
  const row = linked && project.review.rows.find((r) => r.pointId === clip.pointId);
  const x = row ? answer(project,row) : {}, sid = project.review.purpose === 'initial-labeling' ? x.serverId : row?.serverId;
  $("viewer-context").textContent = row ? t("viewerMeta", {review: row.reviewId, point: row.pointId, game: x.gameNumber ?? row.gameNumber ?? "?", server: project.players.find((p) => p.id === sid)?.name ?? t('unassigned'), serve: x.serveNumber ?? clip.serveNumber ?? row.serveNumber ?? "?"}) : linked && clip.pointId ? clip.pointId : mode === "source" ? t("sourceOutside") : clip.label ?? t("statistics");
}, notice);
function setProject(p) {
  project = p;
  if (!loaded) {
    timelineView = p.selection?.timelineView === 'review' && p.review.rows.length ? 'review' : 'full'; loaded = true;
    try {
      const saved = JSON.parse(sessionStorage.getItem('courtside-selection:' + (p.projectId||session.id)) ?? 'null');
      if (saved && Array.isArray(saved.ids) && saved.ids.every(id => typeof id === 'string')) Object.assign(clipSelection, {ids:new Set(saved.ids), anchor:saved.anchor, explicit:true});
    } catch { /* A missing selection does not affect the edit. */ }
  }
  clipSelection.reconcile(p.clips);
  if (timelineView === 'review' && !layout(p,'review').length) timelineView = 'full';
  player.timelineView = timelineView;
  if (!p.overlays.some(o => o.id === selectedOverlay)) selectedOverlay = null;
  $("project-title").textContent = p.title;
  projectStatus();
  saveState(p.needsRebuild?.length ? "savedNeedsRefresh" : "saved");
  for (const id of ['save-state']) {
    if (p.needsRebuild?.length) { $(id).dataset.i18nTitle = 'rebuild'; $(id).title = t('rebuild'); }
    else { delete $(id).dataset.i18nTitle; $(id).removeAttribute('title'); }
  }
  review.setProject(p);
  timeline.setProject(p, timelineView);
  player.setProject(p);
  inspector();
  if (p.needsRebuild?.length) notice("rebuild");
  else notice("");
  for (const view of ['full','review']) {
    $('timeline-'+view).classList.toggle('active', timelineView === view);
    $('timeline-'+view).setAttribute('aria-pressed', String(timelineView === view));
  }
  $('timeline-review').disabled = !layout(p,'review').length;
  const approval = p.approval?.ledgerRevision === p.review.ledgerRevision ? p.approval : {};
  $('confirm-points').checked = approval.pointAttribution === true;
  $('confirm-statistics').checked = approval.statistics === true;
  $('confirm-points').disabled = p.review.purpose === 'vision-events' || !!p.needsRebuild?.length || p.review.rows.some(r => !['resolved','replay'].includes(reviewStatus(r,answer(p,r))));
  $('confirm-statistics').disabled = p.review.purpose === 'vision-events' || !!p.needsRebuild?.length || p.statistics?.status !== 'complete' || p.statistics?.ledgerRevision !== p.review.ledgerRevision;
  refreshExport();
  selectionChanged();
  $("undo").disabled = !p.undo?.length;
  $("redo").disabled = !p.redo?.length;
}
function save(operation) {
  const origin=session;
  const draftId = crypto.randomUUID();
  storeDrafts([...drafts(), { id: draftId, revision: project.revision, operation }]);
  pending++;
  saveState("saving");
  refreshExport();
  queue = queue.then(async () => {
    if (origin!==session) throw Error(t('projectChanged'));
    const result = await origin.api("/api/operation", { revision: project.revision, operation });
    storeDrafts(drafts().filter((d) => d.id !== draftId));
    project = result;
    pending--;
    if (!pending) setProject(result);
    return result;
  }).catch((e) => {
    pending = 0;
    $("recover-draft").hidden = !drafts().length;
    saveState("notSaved");
    refreshExport();
    notice("saveError", {error: e});
    throw e;
  });
  queue.catch(() => {
  });
  return queue;
}
function select(id, overlayId = null) {
  const c = visibleLayout().find((c2) => c2.id === id);
  if (!c) return;
  selectedClip = id;
  selectedOverlay = overlayId;
  player.mode = "edited";
  player.seek(c.startFrame + (overlayId ? Math.max(0, project.overlays.find((o) => o.id === overlayId).startFrame - (project.overlays.find((o) => o.id === overlayId).anchor === "source" ? c.inFrame : 0)) : 0));
  inspector();
  timeline.highlight(id, overlayId, clipSelection.ids);
  timeline.reveal(player.frame);
}
function inspector(labelsOnly = false) {
  if (!project) return;
  const c = project.clips.find((c2) => c2.id === selectedClip) ?? project.clips[0];
  selectedClip = c.id;
  const o = project.overlays.find((o2) => o2.id === selectedOverlay);
  $("selection-name").textContent = o ? o.label ?? t("component." + o.component) : c.pointId ?? c.label ?? c.id;
  if (!labelsOnly) $("clip-in").value = o ? o.startFrame : c.inFrame;
  if (!labelsOnly) $("clip-out").value = o ? o.endFrame : c.kind === "hold" ? c.inFrame + c.durationFrames : c.outFrame;
  $("clip-in").disabled = c.kind === "hold" && !o;
  $("apply-trim").textContent = t(o ? "applyTiming" : "applyTrim");
}
function jump(direction) {
  const clips = visibleLayout().filter((c) => c.pointId);
  const unique = clips.filter((c, i) => i === 0 || c.pointId !== clips[i - 1].pointId);
  if (!unique.length) { notice("noPoints"); return; }
  let index = unique.findIndex((c) => c.pointId === player.clip?.pointId);
  if (index < 0) index = direction < 0 ? unique.length : 0;
  select(unique[Math.max(0, Math.min(unique.length - 1, index + direction))].id);
}
$("play").onclick = () => player.playing ? player.pause() : player.play();
$("prev-frame").onclick = () => player.seek(player.frame - 1);
$("next-frame").onclick = () => player.seek(player.frame + 1);
$("prev-point").onclick = () => jump(-1);
$("next-point").onclick = () => jump(1);
$("edited").onclick = () => player.switchMode("edited");
$("source").onclick = () => player.switchMode("source");
function switchTimeline(view) {
  if (view === timelineView || view === 'review' && !project.review.rows.length) return;
  const clip = player.clip, sf = player.sourceFrame();
  viewPositions[timelineView] = {zoom:timeline.zoom, scroll:$('timeline-scroll').scrollLeft};
  player.pause();
  timelineView = view; player.timelineView = view; player.mode = 'edited';
  const position = viewPositions[view] ?? {zoom:1,scroll:0};
  timeline.zoom = position.zoom;
  setProject(project);
  const clips = visibleLayout();
  const next = clips.find(c => c.id === clip.id) ?? clips.find(c => c.assetId === clip.assetId && sf >= c.inFrame && sf < c.outFrame) ?? clips[0];
  player.seek(next.startFrame + (next.id === clip.id ? Math.max(0,Math.min(length(next)-1,sf-next.inFrame)) : 0));
  $('timeline-scroll').scrollLeft = position.scroll;
}
$('timeline-full').onclick = () => switchTimeline('full');
$('timeline-review').onclick = () => switchTimeline('review');
for (const [id,field] of [['confirm-points','pointAttribution'],['confirm-statistics','statistics']]) $(id).onchange = () => save({type:'approval',field,confirmed:$(id).checked});
$("speed").onchange = () => player.video.playbackRate = Number($("speed").value);
$("apply-trim").onclick = () => {
  const i = Number($("clip-in").value), o = Number($("clip-out").value), c = project.clips.find((c2) => c2.id === selectedClip);
  if (!Number.isInteger(i) || !Number.isInteger(o)) {
    notice("wholeFrames");
    return;
  }
  save(selectedOverlay ? { type: "overlay", id: selectedOverlay, startFrame: i, endFrame: o } : c.kind === "hold" ? { type: "trim", id: c.id, durationFrames: o - i } : { type: "trim", id: c.id, inFrame: i, outFrame: o });
};
$("undo").onclick = () => save({ type: "undo" });
$("redo").onclick = () => save({ type: "redo" });
$("reload").onclick = async () => {
  const origin=session;
  try {
    await queue.catch(() => {
    });
    queue = Promise.resolve();
    const data=await origin.api("/api/project");
    if(session===origin)setProject(data);
  } catch (e) {
    notice(e);
  }
};
document.addEventListener("keydown", (e) => {
  if(switching||!project)return;
  if ($("coach").open || e.target.matches("input,textarea,select,[role=separator]") || $("handoff-dialog").open || $("export-dialog").open) return;
  if (e.code === "Space") {
    e.preventDefault();
    $("play").click();
  }
  if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
    e.preventDefault();
    player.seek(player.frame + (e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 10 : 1));
  }
  if (e.key === "[") jump(-1);
  if (e.key === "]") jump(1);
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
    e.preventDefault();
    const button = $(e.shiftKey ? "redo" : "undo");
    if (!button.disabled) button.click();
  }
});
$("handoff").onclick = async () => {
  const origin=session;
  $("handoff").disabled=true;
  try {
    player.pause();
    await save({ type: "selection", clipId: player.clip.id, frame: player.frame, mode: player.mode, timelineView });
    const handoff = await origin.api("/api/handoff", { revision: project.revision });
    if(origin!==session)return;
    contextData=handoff;
    handoffValues = {title: project.title, path: contextData.projectPath, revision: project.revision, point: player.clip.pointId ?? player.clip.label ?? player.clip.id, mode: player.mode, frame: player.frame};
    handoffText();
    $("handoff-dialog").showModal();
  } catch (e) {
    if(origin===session)notice(e);
  } finally { $("handoff").disabled=false; }
};
$("close-handoff").onclick = () => $("handoff-dialog").close();
$("copy-handoff").onclick = async () => {
  try {
    await navigator.clipboard.writeText($("handoff-text").value);
    $("copy-status").dataset.i18n = "copied"; $("copy-status").textContent = t("copied");
  } catch {
    $("handoff-text").focus();
    $("handoff-text").select();
    $("copy-status").dataset.i18n = "copyFallback"; $("copy-status").textContent = t("copyFallback");
  }
};
$("download-review").onclick = () => {
  const a = document.createElement("a");
  const exported = reviewExport(contextData);
  a.href = URL.createObjectURL(new Blob([JSON.stringify(exported.value, null, 2)], { type: "application/json" }));
  a.download = exported.filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1e3);
};
$("recover-draft").onclick = () => {
  const recovery = { schema: "tennis-local-draft/v1", source: project.review.source, ledgerRevision: project.review.ledgerRevision, projectId: project.projectId, operations: drafts() };
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([JSON.stringify(recovery, null, 2)], { type: "application/json" }));
  a.download = "unsaved-edits.json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1e3);
  notice("draftDownloaded");
};
function selectionChanged() {
  timeline.highlight(selectedClip, selectedOverlay, clipSelection.ids);
  $('selection-count').textContent = t('selectedCount', {count:clipSelection.ids.size});
  refreshExport();
  if ($('export-dialog').open) checkExportScope();
}
function exportOptions() {
  return {scope:$('export-scope').value, clipIds:project.clips.filter(c => clipSelection.ids.has(c.id)).map(c => c.id),
    cut:$('export-cut').value, leadMs:Number($('export-lead').value), planKey:exportDefaults?.playCut?.key,
    width:Number($('export-width').value), height:Number($('export-height').value), fps:$('export-fps').value === 'project' ? String(project.fps) : $('export-fps').value, bitrate:$('export-bitrate').value, filename:$('export-filename').value.trim()};
}
async function checkExportScope() {
  const {scope, clipIds, cut, leadMs} = exportOptions(), key = JSON.stringify([project.revision, scope, scope === 'selected' ? clipIds : [], cut, leadMs]);
  if (key === settingsKey) return;
  const request = ++settingsRequest;
  settingsKey = key; settingsBusy = true; exportError = null; refreshExport();
  if (scope === 'selected' && !clipIds.length) { settingsBusy = false; refreshExport(); return; }
  const query = new URLSearchParams({scope,cut,leadMs});
  if (scope === 'selected') for (const id of clipIds) query.append('clipId', id);
  try {
    const result = await api('/api/export-settings?' + query);
    if (request !== settingsRequest) return;
    if (!exportDefaults) for (const k of ['width','height','filename','directory']) $('export-' + k).value = result[k];
    exportDefaults = result;
  } catch(e) { if (request === settingsRequest) { settingsKey = null; exportError = e; } }
  finally { if (request === settingsRequest) { settingsBusy = false; refreshExport(); } }
}
function refreshExport() {
  if (!project) return;
  $('export-fps').options[0].textContent = t('matchTimelineFps', {fps:Number(rate(project).toFixed(3))});
  const sourceBitrate = exportDefaults?.sourceVideoBitrate, sourceOption = $('export-bitrate').options[1];
  sourceOption.disabled = !sourceBitrate;
  sourceOption.textContent = sourceBitrate ? t('bitrateSourceValue', {mbps:Number((sourceBitrate/1e6).toFixed(2))}) : t('bitrateSourceUnavailable');
  $('export-video').disabled = false;
  $('export-video').title = t('export');
  $('export-scope').options[1].textContent = t('exportSelected', {count:clipSelection.ids.size});
  const options = exportOptions(), outputRate = rate(options);
  const compact = options.cut === 'play', plan = compact && settingsKey && !settingsBusy && exportDefaults?.playCut;
  $('export-lead').disabled = !compact;
  $('export-changes').textContent = plan ? t('cutChanges', {seconds:(plan.removedFrames/rate(project)).toFixed(2), removed:plan.omittedAttempts.length, kept:plan.keptUnchanged.length}) : compact ? '—' : t('currentEdit');
  $('export-changes').title = plan ? plan.keptUnchanged.join(', ') : '';
  const hdr=project.assets.some(a=>a.colorTransform && project.clips.some(c=>c.assetId===a.id && (options.scope==='full'||clipSelection.ids.has(c.id))));
  $('export-format').textContent = 'MP4 · H.264 · ' + (hdr?'HDR → ':'') + 'SDR Rec.709';
  const summary = exportSummary(project, options, plan?.frames);
  const empty = options.scope === 'selected' && !clipSelection.ids.size;
  const valid = !empty && (!compact || !!plan) && $('export-form').checkValidity() && outputRate >= 1 && outputRate <= 240;
  $('export-duration').textContent = valid ? t('durationFrames', {seconds: summary.seconds.toFixed(2), frames: summary.frames}) : '—';
  const audio = exportDefaults?.audio ?? project.audio;
  $('export-audio').textContent = audio ? t(audio.channels===1?'audioMono':'audioSettings', {rate:audio.sampleRate/1000, channels:audio.channels}) : t('silentAudio');
  $('export-warning').hidden = !project.needsRebuild?.length;
  const running = exportJob.state === 'running';
  const percent = Math.max(0, Math.min(100, Number(exportJob.progressPercent) || 0));
  $('export-progress-row').hidden = !['running','complete','failed'].includes(exportJob.state);
  $('export-progress').value = percent;
  $('export-percent').textContent = percent.toFixed(1) + '%';
  $('start-export').disabled = exportBusy || settingsBusy || !!exportError || running || pickerBusy || pending > 0 || drafts().length > 0 || !valid;
  $('browse-export').disabled = pickerBusy;
  $('export-status').textContent = exportError ? errorText(exportError.message) : empty ? t('selectExportClips') : pickerBusy ? t('pickerOpen') : exportBusy || settingsBusy ? t('exportChecking') : running ? t('exportStage.' + (exportJob.stage ?? 'compositing')) : pending ? t('exportWaiting') : drafts().length ? t('exportUnsaved') : exportJob.state === 'failed' ? errorText(exportJob.error) : exportJob.state === 'complete' ? t('exportComplete') + ' · ' + t('exportJobRevision', {revision:exportJob.revision}) : !valid ? t('invalidExport') : '';
  $('export-download').hidden = exportJob.state !== 'complete';
  $('export-download').href = url('/api/export');
  $('export-download').download = exportJob.settings?.filename ?? 'edited.mp4';
}
$('export-form').onsubmit = e => { e.preventDefault(); if (!$('start-export').disabled) $('start-export').click(); };
$('export-form').oninput = e => { if (['export-width','export-height'].includes(e.target.id)) $('export-size').value = 'custom'; exportError = null; refreshExport(); };
for (const key of ['scope', 'cut', 'lead']) $('export-' + key).onchange = () => checkExportScope();
$('export-size').onchange = () => {
  const value = $('export-size').value;
  if (value !== 'custom') {
    const [w,h] = value === 'project' ? [project.width, project.height] : value.split('x').map(Number);
    $('export-width').value = w; $('export-height').value = h;
  }
  refreshExport();
};
$('browse-export').onclick = async () => {
  pickerBusy = true; exportError = null; refreshExport();
  try { const result = await api('/api/pick-directory', {directory:$('export-directory').value}); if (result.directory) $('export-directory').value = result.directory; }
  catch(e) { exportError = e; }
  finally { pickerBusy = false; refreshExport(); }
};
$('export-video').onclick = async () => {
  player.pause();
  settingsKey = null;
  exportBusy = true; exportError = null;
  refreshExport(); $('export-dialog').showModal();
  try {
    await checkExportScope();
    exportJob = await api('/api/job');
    if (exportJob.state === 'running') { clearTimeout(exportTimer); exportTimer = setTimeout(poll, 1000); }
  } catch (e) { exportError = e; }
  finally { exportBusy = false; refreshExport(); }
};
$('close-export').onclick = () => $('export-dialog').close();
$('start-export').onclick = async () => {
  exportBusy = true; exportError = null; refreshExport();
  try {
    await queue;
    if (drafts().length) return;
    exportJob = await api('/api/render', {revision: project.revision, userRequested:true, options:exportOptions(), directory:$('export-directory').value.trim()});
    clearTimeout(exportTimer); exportTimer = setTimeout(poll, 500);
  } catch (e) { exportError = e; }
  finally { exportBusy = false; refreshExport(); }
};
async function poll() {
  const origin=session;
  try {
    const job = await origin.api('/api/job');
    if(session!==origin)return;
    exportJob=job;
    exportError = null;
    refreshExport();
    if (exportJob.state === 'running') {
      if (!$('export-dialog').open) notice('exporting', {percent:(exportJob.progressPercent ?? 0).toFixed(1)});
      clearTimeout(exportTimer); exportTimer = setTimeout(poll, 1000);
    } else if (exportJob.state === 'complete') notice('exportComplete');
    else notice(exportJob.error ? new Error(exportJob.error) : 'exportStopped');
  } catch (e) { if(session===origin){exportError = e; refreshExport(); notice(e);} }
}
window.addEventListener("beforeunload", (e) => {
  if (pending) {
    e.preventDefault();
    e.returnValue = "";
  }
});

const memories = new Map();
const picker = $('edit-project');
const multi = () => workspace.projects.length>1;
function projectMenu(node,onswitch){
  node.hidden=!multi();
  if(node.hidden)return;
  const matches=workspace.projects;
  node.replaceChildren(...matches.map(({title,id},i)=>{
    const duplicate=matches.some(p=>p.id!==id&&p.title===title);
    return new Option((duplicate?(i+1)+' · ':'')+title,id);
  }));
  node.value=session.id;node.title=project.title;
  node.setAttribute('aria-label',t('chooseProject'));
  node.onchange=()=>{
    const id=node.value;
    node.value=session.id;
    if(id!==session.id)onswitch(id);
  };
}
function activate(opened){
  if(session){
    memories.set(session.id,{timelineView,frame:player.frame,clipId:player.clip?.id,
      revision:project.revision,mode:player.mode,positions:viewPositions,
      zoom:timeline.zoom,scroll:$('timeline-scroll').scrollLeft,rate:$('speed').value,
      trim:[$('clip-in').value,$('clip-out').value],selectedOverlay});
    player.reset();
    session.release?.();
    clearTimeout(exportTimer);settingsRequest++;
    exportJob={state:'idle'};exportError=settingsKey=exportDefaults=null;
    settingsBusy=false;$('export-form').reset();
    $('handoff-text').value='';contextData=handoffValues=null;
    $('timeline-scroll').scrollLeft=0;
    selectedOverlay=selectedClip=null;clipSelection=new ClipSelection();
    loaded=false;queue=Promise.resolve();
  }
  session=opened;
  const p=session.project;
  const last=memories.get(session.id);
  const remembered=last?.revision===p.revision?last:(p.selection??opened.start);
  viewPositions=last?.positions||{};
  timeline.zoom=last?.zoom||1;
  if(remembered&&remembered===last){
    timelineView=last.timelineView;
    loaded=true;
    try{
      const saved=JSON.parse(sessionStorage.getItem('courtside-selection:'+(p.projectId||session.id))||'null');
      if(saved)Object.assign(clipSelection,{ids:new Set(saved.ids),anchor:saved.anchor,explicit:true});
    }catch{}
  }
  review.changeProject(session.id);
  $('speed').value=last?.rate||'1';player.video.defaultPlaybackRate=Number($('speed').value);
  setProject(p);
  workspace.select(session.id);
  projectMenu(picker,openProject);
  $('project-title').hidden=multi();
  if(remembered?.clipId&&visibleLayout().some(c=>c.id===remembered.clipId)){
    select(remembered.clipId,remembered.selectedOverlay);
    player.mode=remembered.mode??'edited';
    player.seek(remembered.frame??0);
    if(remembered.trim){
      $('clip-in').value=remembered.trim[0];$('clip-out').value=remembered.trim[1];
      $('timeline-scroll').scrollLeft=remembered.scroll;
    }
  }
  $('recover-draft').hidden=!drafts().length;
  if(drafts().length)notice('draftAvailable');
  $('coach-open').disabled=false;
}
async function showCoach(where,ready){
  const origin=session;
  player.pause();
  $('coach-open').disabled=true;
  try{
    await queue;
    const {openCoach}=await import('./coach.js');
    if(session!==origin)return;
    await openCoach({project,api:origin.api,url:origin.url,lang:getLocale(),
      assetId:player.asset?.id,time:player.sourceFrame()/player.fps,where,ready,accessory:workspace.accessory,
      chooser:multi()?{menu:projectMenu,open:openProject}:null});
  }catch(error){
    if($('coach').open)$('coach').close();
    notice(error);
  }finally{$('coach-open').disabled=false;}
}
async function openProject(id,coach=null){
  if(switching||id===session?.id)return;
  const tell=coach?.fail||notice;
  if(pickerBusy||exportBusy||$('handoff').disabled||$('coach-open').disabled){
    tell(new Error(t('finishAction')));return;
  }
  switching=true;
  // Wait for this project's edits before replacing any public controls.
  // Keep the old session operational if the new project cannot be loaded.
  const editor=$('app'),dialog=$('coach');
  editor.inert=true;dialog.inert=true;
  editor.setAttribute('aria-busy','true');
  if(coach)coach.flash(t('changingProject'));else notice('changingProject');
  let opened;
  try{
    await queue;
    opened=await workspace.open(id);
    let ready;
    if(coach){
      ready=await opened.api('/api/coach');
      if(ready.projectRevision!==opened.project.revision)throw Error(t('projectChanged'));
    }
    if(pending)throw Error(t('finishAction'));
    coach?.release();
    activate(opened);
    if(coach)await showCoach(coach.where,ready);
  }catch(error){
    if(opened&&session!==opened)opened.release?.();
    coach?.flash('');
    if(session===opened)notice(error);else tell(error);
  }finally{
    switching=false;
    editor.removeAttribute('aria-busy');
    editor.inert=dialog.inert=false;
  }
}
try {
  workspace=await connect();
  activate(await workspace.open(workspace.initial));
  $('coach-open').onclick=()=>showCoach();
  if(workspace.where)await showCoach(workspace.where);
} catch(e){
  notice(e);
  saveState('notConnected');
}

