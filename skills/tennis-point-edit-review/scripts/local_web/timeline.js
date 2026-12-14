import { t } from "./i18n.js";
import { zoomAt, wheelPixels, clamp, MIN_ZOOM, MAX_ZOOM, sliderZoom, zoomSlider, timelineScale } from "./view-state.js";
import { $, el, layout, length, bounds, rate, tc, snapEdge, viewOverlays, gameSegments } from "./model.js";
export class Timeline {
  constructor(url, select, seek, save) {
    this.url = url;
    this.select = select;
    this.seek = seek;
    this.save = save;
    this.zoom = 1;
    $('zoom').oninput = () => {
      const scroller = $('timeline-scroll'), pointer = scroller.clientWidth / 2;
      const next = sliderZoom($('zoom').value), scroll = (scroller.scrollLeft + pointer) * next / this.zoom - pointer;
      this.setZoom(next, scroll);
    };
    $('timeline-fit').onclick = () => this.setZoom(1, 0);
    $('game-jump').onchange = () => {
      const game = this.games?.find(g => String(g.startFrame) === $('game-jump').value);
      if (game) this.select(game.clipId);
    };
    $('timeline-panel').addEventListener('wheel', e => {
      if (!this.p || !(e.altKey || e.ctrlKey || e.metaKey)) return;
      e.preventDefault();
      const scroller = $('timeline-scroll'), delta = wheelPixels(e, scroller.clientWidth);
      if (e.altKey) {
        const pointer = Math.max(0, Math.min(scroller.clientWidth, e.clientX - scroller.getBoundingClientRect().left));
        const next = zoomAt(this.zoom, delta, scroller.scrollLeft, pointer);
        this.setZoom(next.zoom, next.scroll);
      } else scroller.scrollLeft += delta;
    }, {passive: false});
    $('timeline-scroll').addEventListener('scroll', () => this.alignLabels());
    new ResizeObserver(() => {
      if (this.p) this.render();
    }).observe($("timeline-scroll"));
    $("ruler").onpointerdown = (e) => this.scrub(e);
    $("playhead").onpointerdown = (e) => this.scrub(e);
    $("playhead").onkeydown = (e) => {
      if (["ArrowLeft", "ArrowRight"].includes(e.key)) {
        e.preventDefault();
        e.stopPropagation();
        this.seek(this.frame + (e.key === "ArrowLeft" ? -1 : 1));
      }
    };
  }
  alignLabels() {
    document.querySelector('.track-labels').style.transform = `translateY(${-$('timeline-scroll').scrollTop}px)`;
  }
  setZoom(value, scroll) {
    this.zoom = clamp(value, MIN_ZOOM, MAX_ZOOM);
    if (!this.p) return;
    this.render();
    $('timeline-scroll').scrollLeft = Math.max(0, scroll);
  }
  setProject(p, view = 'full') {
    this.p = p;
    this.view = view;
    this.render();
  }
  reveal(frame) {
    const scroller = $('timeline-scroll'), x = frame * this.px;
    if (x < scroller.scrollLeft + 12 || x > scroller.scrollLeft + scroller.clientWidth - 12) scroller.scrollLeft = Math.max(0, x - 20);
  }
  scrub(e) {
    e.preventDefault();
    const move = (event) => {
      const box = $("timeline").getBoundingClientRect();
      this.seek(Math.max(0, Math.min(this.total - 1, Math.round((event.clientX - box.left) / this.px))));
    };
    move(e);
    let last = 0;
    const update = (event) => {
      if (performance.now() - last > 70) {
        last = performance.now();
        move(event);
      }
    };
    const end = (event) => {
      move(event);
      document.removeEventListener("pointermove", update);
      document.removeEventListener("pointerup", end);
    };
    document.addEventListener("pointermove", update);
    document.addEventListener("pointerup", end, { once: true });
  }
  render() {
    const clips = layout(this.p, this.view);
    const overlays = viewOverlays(this.p, this.view).filter(o => clips.some(c => c.id === o.clipId));
    const reviewLanes = ["reviewId", "reviewLabel", "explanation"].filter(component => overlays.some(o => o.component === component));
    const reviewHeight = reviewLanes.length * 24;
    document.documentElement.style.setProperty("--review-height", reviewHeight + "px");
    document.querySelector(".track-labels>div:last-child").hidden = !reviewHeight;
    $("review-track").hidden = !reviewHeight;
    this.clips = clips;
    this.total = clips.at(-1).endFrame;
    this.fps = rate(this.p);
    const {pixelsPerFrame, width} = timelineScale(this.total, $("timeline-scroll").clientWidth, this.zoom);
    this.px = pixelsPerFrame;
    $('zoom').value = zoomSlider(this.zoom);
    const level = this.zoom === 1 ? t('fitAll') : this.zoom.toFixed(this.zoom < 10 ? 1 : 0) + '×';
    $('zoom').setAttribute('aria-valuetext', level);
    $('zoom-level').textContent = level;
    $("timeline").style.width = width + "px";
    for (const id of ["ruler", "game-track", "game-jump", "video-track", "score-track", "serve-track", "stats-track", "review-track"]) $(id).replaceChildren();
    this.games = gameSegments(this.p, this.view);
    this.gameButtons = [];
    for (const [index, game] of this.games.entries()) {
      const name = game.gameNumber == null ? t('unassignedGame') : game.setNumber == null
        ? t('gameName', {game:game.gameNumber}) : t('setGameName', {set:game.setNumber, game:game.gameNumber});
      const block = el('button', name, {type:'button', class:'game-block', 'data-game-index':index, title:name, 'aria-label':t('jumpGame', {name})});
      block.style.left = game.startFrame * this.px + 'px';
      block.style.width = (game.endFrame - game.startFrame) * this.px + 'px';
      block.onclick = () => this.select(game.clipId);
      $('game-track').append(block);
      $('game-jump').append(el('option', name, {value:game.startFrame}));
      this.gameButtons.push(block);
    }
    const step = Math.max(1, Math.ceil(90 / (this.fps * this.px)));
    for (let second = 0; second < this.total / this.fps; second += step) {
      const tick = el("span", tc(Math.round(second * this.fps), this.fps), { class: "tick" });
      tick.style.left = second * this.fps * this.px + "px";
      $("ruler").append(tick);
    }
    this.clipBlocks = new Map();
    for (const c of clips) {
      const block = el("div", null, { class: "clip-block", "data-clip": c.id, draggable: "true", tabindex: "0", role: "button", "aria-label": t("clipName", {name: c.pointId ?? c.label ?? c.id}) });
      block.style.left = c.startFrame * this.px + "px";
      block.style.width = length(c) * this.px + "px";
      const url=this.url(`/api/frame?asset=${c.assetId}&frame=${c.inFrame}`,'thumbnail');
      const img = el("img", null, { alt: "", loading: "lazy" });
      if(typeof url==='string')img.src=url;
      else if(url)url.then(src=>{if(src&&img.isConnected)img.src=src;},()=>{});
      block.append(img, el("span", c.pointId ?? c.label ?? c.id, { class: "clip-caption" }));
      block.onpointerdown = e => {
        block.draggable = !(e.ctrlKey || e.metaKey || e.shiftKey);
        if (!block.draggable) e.preventDefault();
      };
      block.onclick = e => { if (!this.trimming) this.select(c.id, null, e); };
      block.onkeydown = (e) => {
        if (e.key === "Enter") { e.preventDefault(); this.select(c.id, null, e); }
      };
      block.ondragstart = (e) => {
        if (this.trimming) {
          e.preventDefault();
          return;
        }
        e.dataTransfer.setData("text/plain", c.id);
        e.dataTransfer.effectAllowed = "move";
      };
      block.ondragover = (e) => e.preventDefault();
      block.ondrop = (e) => {
        e.preventDefault();
        const id = e.dataTransfer.getData("text/plain");
        if (id === c.id || !clips.some((v) => v.id === id)) return;
        const ids = clips.map((v) => v.id).filter((v) => v !== id);
        ids.splice(ids.indexOf(c.id) + (e.offsetX > block.clientWidth / 2 ? 1 : 0), 0, id);
        let next = 0;
        const visible = new Set(ids);
        this.save({ type: "reorder", ids: this.p.clips.map(c => visible.has(c.id) ? ids[next++] : c.id) });
      };
      for (const side of ["start", "end"]) {
        const handle = el("span", "", { class: "trim-handle " + side, role: "separator", "aria-label": t(side === "start" ? "trimStart" : "trimEnd", {id: c.id}) });
        handle.onpointerdown = (e) => {
          if (e.ctrlKey || e.metaKey || e.shiftKey) { e.preventDefault(); return; }
          this.trim(e, c, side, block);
        };
        handle.onclick = (e) => { e.stopPropagation(); if (e.ctrlKey || e.metaKey || e.shiftKey) this.select(c.id, null, e); };
        block.append(handle);
      }
      $("video-track").append(block);
      this.clipBlocks.set(c.id, block);
    }
    for (const o of overlays) {
      const c = clips.find((v) => v.id === o.clipId), [a, b] = bounds(o, c);
      if (b <= a) continue;
      const track = o.component === "scoreboard" ? "score-track" : ["serveLabel", "serveSpeed"].includes(o.component) ? "serve-track" : o.component === "statsPanel" ? "stats-track" : "review-track";
      const bar = el("button", o.label ?? t("component." + o.component), { class: "overlay-block " + o.component, "data-overlay-id": o.id, title: t("overlayHint", {name: o.label ?? t("component." + o.component)}) });
      bar.style.left = (c.startFrame + a) * this.px + "px";
      bar.style.width = Math.max(3, (b - a) * this.px) + "px";
      if (track === "review-track") bar.style.top = (2 + reviewLanes.indexOf(o.component) * 24) + "px";
      bar.onclick = () => {
        if (!this.trimming) this.select(c.id, o.id);
      };
      bar.onpointerdown = (e) => this.overlayDrag(e, o, c, bar, "move");
      for (const side of ["start", "end"]) {
        const handle = el("span", "", { class: "trim-handle " + side, "aria-hidden": "true" });
        handle.onpointerdown = (e) => this.overlayDrag(e, o, c, bar, side);
        bar.append(handle);
      }
      $(track).append(bar);
    }
    $("timeline-duration").textContent = tc(this.total, this.fps);
    this.setFrame(this.frame ?? 0);
    this.highlight(this.selectedClip, this.selectedOverlay);
    this.alignLabels();
  }
  trim(e, c, side, block) {
    e.stopPropagation();
    e.preventDefault();
    this.trimming = true;
    const start = e.clientX, baseIn = c.inFrame, baseOut = c.outFrame, baseDuration = length(c), limit = this.p.assets.find((a) => a.id === c.assetId).frames;
    let changed;
    const move = (event) => {
      const raw = Math.round((event.clientX - start) / this.px);
      const snap = snapEdge(raw, side === 'start' ? c.startFrame : c.endFrame, this.frame, this.px, event.shiftKey);
      const delta = snap.delta;
      if (c.kind === "hold") {
        const n = Math.max(1, baseDuration + delta * (side === "start" ? -1 : 1));
        changed = { type: "trim", id: c.id, durationFrames: n };
        block.style.width = n * this.px + "px";
      } else {
        const i = side === "start" ? Math.max(0, Math.min(baseOut - 1, baseIn + delta)) : baseIn, o = side === "end" ? Math.max(baseIn + 1, Math.min(limit, baseOut + delta)) : baseOut;
        changed = { type: "trim", id: c.id, inFrame: i, outFrame: o };
        block.style.width = (o - i) * this.px + "px";
      }
      const applied = c.kind === 'hold' ? (changed.durationFrames-baseDuration)*(side==='start'?-1:1) : side==='start' ? changed.inFrame-baseIn : changed.outFrame-baseOut;
      $('playhead').classList.toggle('snapped', snap.snapped && applied === delta);
    };
    const end = (event) => {
      move(event);
      $('playhead').classList.remove('snapped');
      document.removeEventListener("pointermove", move);
      document.removeEventListener("pointerup", end);
      setTimeout(() => this.trimming = false, 0);
      const different = changed && (c.kind === 'hold' ? changed.durationFrames !== baseDuration : changed.inFrame !== baseIn || changed.outFrame !== baseOut);
      if (different) this.save(changed);
      else this.select(c.id, null, event);
    };
    document.addEventListener("pointermove", move);
    document.addEventListener("pointerup", end, { once: true });
  }
  setFrame(frame) {
    this.frame = frame;
    const clip = this.clips?.find(c => frame >= c.startFrame && frame < c.endFrame);
    const block = this.clipBlocks?.get(clip?.id);
    if (block !== this.currentClipBlock) {
      this.currentClipBlock?.classList.remove('under-playhead');
      block?.classList.add('under-playhead');
      this.currentClipBlock = block;
    }
    $("playhead").style.left = frame * this.px + "px";
    $("playhead").setAttribute("aria-valuenow", frame);
    $("playhead").setAttribute("aria-valuemin", 0);
    $("playhead").setAttribute("aria-valuemax", Math.max(0, this.total - 1));
    const index = this.games?.findIndex(g => frame >= g.startFrame && frame < g.endFrame) ?? -1;
    for (const [i, block] of (this.gameButtons ?? []).entries()) {
      block.classList.toggle('current', i === index);
      if (i === index) block.setAttribute('aria-current', 'true');
      else block.removeAttribute('aria-current');
    }
    if (index >= 0) $('game-jump').value = String(this.games[index].startFrame);
  }
  overlayDrag(e, o, c, bar, side) {
    e.stopPropagation();
    e.preventDefault();
    const x = e.clientX, offset = o.anchor === "source" ? c.inFrame : 0, limit = offset + length(c), span = o.endFrame - o.startFrame;
    let operation;
    const move = (event) => {
      const delta = Math.round((event.clientX - x) / this.px);
      if (!delta) return;
      this.trimming = true;
      let start = o.startFrame, end2 = o.endFrame;
      if (side === "start") start = Math.max(offset, Math.min(end2 - 1, start + delta));
      else if (side === "end") end2 = Math.min(limit, Math.max(start + 1, end2 + delta));
      else {
        start = Math.max(offset, Math.min(Math.max(offset, limit - span), start + delta));
        end2 = Math.min(limit, start + span);
      }
      operation = { type: "overlay", id: o.id, startFrame: start, endFrame: end2 };
      bar.style.left = (c.startFrame + Math.max(0, start - offset)) * this.px + "px";
      bar.style.width = Math.max(3, (Math.min(limit, end2) - Math.max(offset, start)) * this.px) + "px";
    };
    const end = () => {
      document.removeEventListener("pointermove", move);
      document.removeEventListener("pointerup", end);
      if (operation) this.save(operation);
      else this.select(c.id, o.id);
      setTimeout(() => this.trimming = false, 0);
    };
    document.addEventListener("pointermove", move);
    document.addEventListener("pointerup", end, { once: true });
  }
  highlight(clipId, overlayId, clipIds = this.selectedIds ?? new Set()) {
    this.selectedClip = clipId; this.selectedOverlay = overlayId;
    this.selectedIds = clipIds;
    for (const e of document.querySelectorAll(".clip-block")) {
      e.classList.toggle("selected", clipIds.has(e.dataset.clip));
      e.classList.toggle("focused", e.dataset.clip === clipId);
      e.setAttribute('aria-pressed', String(clipIds.has(e.dataset.clip)));
      if (e.dataset.clip === clipId) e.setAttribute('aria-current', 'true');
      else e.removeAttribute('aria-current');
    }
    for (const e of document.querySelectorAll(".overlay-block")) e.classList.toggle("selected", e.dataset.overlayId === overlayId);
  }
}
