import { t } from "./i18n.js";
import { $, el, answer, causes, changeAnswer, reviewStatus, reviewBadge, reviewModes } from "./model.js";
import { VisionReview } from './vision-review.js';
export class Review {
  constructor(select, save, selectEvent) {
    this.select = select;
    this.save = save;
    this.vision = new VisionReview(selectEvent, save);
    this.nodes = /* @__PURE__ */ new Map();
    this.scrollPositions = {};
    for (const mode of ['points','events']) $('review-'+mode).onclick = () => this.switchMode(mode);
    $("search").oninput = () => this.search();
    $("search").onkeydown = (e) => {
      if (e.key === "Enter") document.querySelector(".search-match")?.scrollIntoView({ block: "center" });
    };
  }
  changeProject(id) {
    const v=this.vision;
    v.tick();
    this.perProject ??= new Map();
    if(this.projectKey)this.perProject.set(this.projectKey,{drafts:v.drafts,elapsed:v.elapsed});
    this.projectKey=id;
    // Event IDs and review rows can be identical across different videos.
    this.p=this.ids=this.mode=this.renderedMode=this.highlightedPoint=null;
    this.scrollPositions={};
    this.nodes.clear();
    v.nodes.clear();
    v.p=v.active=v.key=null;
    Object.assign(v,this.perProject.get(id)??{drafts:new Map(),elapsed:new Map()});
    $('review-list').replaceChildren();
    $('search').value='';
    $('search-count').textContent='';
  }
  setProject(p) {
    const modes = reviewModes(p);
    if (this.p?.projectId !== p.projectId || !this.mode) {
      this.mode = modes[0];
      try { const saved=sessionStorage.getItem('courtside-review-mode:'+(p.projectId||this.projectKey)); if(modes.includes(saved)) this.mode=saved; } catch { /* View choice is optional. */ }
    }
    if (!modes.includes(this.mode)) this.mode=modes[0];
    if (this.renderedMode !== this.mode) { this.ids=null; this.vision.key=null; }
    this.renderedMode=this.mode;
    this.p = p;
    this.renderModes();
    this.vision.setVisible(this.mode==='events');
    if (this.mode==='events') { this.vision.setProject(p); return; }
    const ids = JSON.stringify([p.review.rows, p.players]);
    if (this.ids !== ids) {
      this.ids = ids;
      const scroll = $("review-list").scrollTop;
      this.build();
      $("review-list").scrollTop = scroll;
    }
    this.localize();
    this.sync();
  }
  renderModes() {
    const modes=reviewModes(this.p);
    $('review-modes').hidden=modes.length<2;
    for(const mode of ['points','events']) {
      const button=$('review-'+mode);
      button.textContent=t(mode==='points' ? 'pointReview' : 'eventReview');
      button.classList.toggle('active',mode===this.mode);
      button.setAttribute('aria-pressed',String(mode===this.mode));
    }
  }
  switchMode(mode) {
    if(mode===this.mode || !reviewModes(this.p).includes(mode)) return;
    document.activeElement?.blur();
    this.scrollPositions[this.mode]=$('review-list').scrollTop;
    this.mode=mode;
    try { sessionStorage.setItem('courtside-review-mode:'+(this.p.projectId||this.projectKey),mode); } catch { /* View still changes. */ }
    this.setProject(this.p);
    $('review-list').scrollTop=this.scrollPositions[mode] ?? 0;
    this.search();
  }
  build() {
    this.nodes.clear();
    $("review-list").replaceChildren();
    for (const r of this.p.review.rows) {
      const card = el("article", null, { "data-point": r.pointId, class: "point-card" }), head = el("button", r.reviewId + " / " + r.pointId, { class: "point-heading", "aria-label": t("jump", {point: r.pointId}) });
      head.onclick = () => this.select(r.pointId);
      card.tabIndex = 0;
      card.onclick = (event) => {
        if (event.target.closest('input,textarea,select,button,label,a,[contenteditable]')) return;
        if (window.getSelection()?.isCollapsed === false) return;
        this.select(r.pointId);
      };
      card.onkeydown = (event) => {
        if (event.target === card && ['Enter', ' '].includes(event.key)) {
          event.preventDefault(); event.stopPropagation(); this.select(r.pointId);
        }
      };
      card.append(head, el("span", "", { class: "row-status" }));
      card.append(el("div", "", { class: "point-meta" }), el("p", r.reason ?? "", { class: "point-reason" }));
      const inputs = [];
      const labels = [];
      if (this.p.review.purpose === 'initial-labeling') {
        const group = el('div', null, {class:'review-checks'});
        for (const field of ['serverId','serveNumber','gameNumber','setNumber']) {
          const lab = el('label'), title = el('span', t(field));
          const input = el(field === 'serverId' || field === 'serveNumber' ? 'select' : 'input', null, {'aria-label':r.pointId+' '+t(field)});
          if (input.tagName === 'SELECT') {
            input.append(el('option', t('unassigned'), {value:''}));
            for (const [id,name] of field === 'serverId' ? this.p.players.map(p=>[p.id,p.name]) : [[1,'1'],[2,'2']]) input.append(el('option', name, {value:id}));
          } else { input.type='number'; input.min='1'; input.step='1'; input.style.width='5em'; }
          input.onchange = () => { if (!input.checkValidity()) { input.reportValidity(); return; } this.changed(r, field, input.value === '' ? null : field === 'serverId' ? input.value : Number(input.value)); };
          lab.append(title,input); group.append(lab); labels.push({field,input,title});
        }
        card.append(group);
      }
      for (const [field, choices] of [["scoringPlayerId", [...this.p.players.map((p) => [p.id, p.name]), ["undetermined", t("uncertain")]]], ["deadBallType", causes]]) {
        const group = el("fieldset", null, { class: "choices " + (field === "deadBallType" ? "causes" : "winners") });
        group.append(el("legend", t(field === "deadBallType" ? "deadBall" : "winner")));
        for (const [value, label] of choices) {
          const lab = el("label", null, { class: "choice" }), input = el("input", null, { type: "radio", name: field + r.pointId, value, "aria-label": r.pointId + " " + label });
          lab.append(input, el("span", label));
          group.append(lab);
          input.onchange = () => this.changed(r, field, value);
          inputs.push({ input, field, value, lab });
        }
        card.append(group);
      }
      const checks = el("div", null, { class: "review-checks" });
      for (const field of ["doubleFaultConfirmed", "extra", "reviewConfirmed", ...r.countingIssueRequired ? ["countingIssueResolved"] : []]) {
        const label = t(field);
        const lab = el("label"), input = el("input", null, { type: "checkbox", "aria-label": r.pointId + " " + label });
        lab.append(input, el("span", label));
        checks.append(lab);
        input.onchange = () => this.changed(r, field, input.checked || (field === "doubleFaultConfirmed" ? null : false));
        inputs.push({ input, field, lab });
      }
      card.append(checks);
      const note = el("textarea", null, { "aria-label": t("note", {point: r.pointId}), placeholder: t("notePlaceholder"), rows: "2" });
      let timer;
      note.oninput = () => {
        clearTimeout(timer);
        this.p.answers[r.pointId] = { ...answer(this.p, r), note: note.value };
        timer = setTimeout(() => this.changed(r, "note", note.value), 400);
      };
      note.onblur = () => {
        clearTimeout(timer);
        if (note.value !== this.savedNotes?.[r.pointId]) this.changed(r, "note", note.value);
      };
      card.append(note);
      this.nodes.set(r.pointId, { card, inputs, note, labels });
      $("review-list").append(card);
    }
  }
  localize() {
    this.renderModes();
    if (this.mode==='events') { this.vision.localize(); return; }
    $('review-panel').setAttribute('aria-label', t(this.p.review.purpose === 'initial-labeling' ? 'initialLabeling' : 'review'));
    for (const r of this.p.review.rows) {
      const n = this.nodes.get(r.pointId), x = answer(this.p,r), sid = this.p.review.purpose === 'initial-labeling' ? x.serverId : r.serverId, server = this.p.players.find(p => p.id === sid)?.name ?? t('unassigned');
      n.card.querySelector('.point-heading').setAttribute('aria-label', t('jump', {point: r.pointId}));
      n.card.setAttribute('aria-label', t('jump', {point: r.pointId}));
      n.card.querySelector('.point-meta').textContent = t('pointMeta', {set: x.setNumber ?? r.setNumber ?? '?', game: x.gameNumber ?? r.gameNumber ?? '?', server, serve: (r.serveNumbers ?? [x.serveNumber ?? r.serveNumber ?? '?']).join(' → ')});
      for (const {field,input,title} of n.labels) {
        title.textContent=t(field); input.setAttribute('aria-label',r.pointId+' '+t(field));
        if (input.tagName==='SELECT') input.options[0].textContent=t('unassigned');
      }
      n.card.querySelector('.winners legend').textContent = t('winner');
      n.card.querySelector('.causes legend').textContent = t('deadBall');
      for (const {input, field, value, lab} of n.inputs) {
        const label = field === 'scoringPlayerId' ? value === 'undetermined' ? t('uncertain') : this.p.players.find(p => p.id === value).name : field === 'deadBallType' ? t('cause.' + value) : t(field);
        lab.querySelector('span').textContent = label;
        lab.title = label;
        input.setAttribute('aria-label', r.pointId + ' ' + label);
      }
      n.note.placeholder = t('notePlaceholder');
      n.note.setAttribute('aria-label', t('note', {point: r.pointId}));
    }
    this.progress();
  }
  progress() {
    let reviewed = 0, unknown = 0;
    for (const r of this.p.review.rows) {
      const x = answer(this.p, r), status = reviewStatus(r, x);
      if (x.reviewConfirmed) reviewed++;
      if (status === 'unresolved') unknown++;
      this.nodes.get(r.pointId).card.querySelector('.row-status').textContent = t(reviewBadge(r, x));
    }
    $('review-progress').textContent = t('progress', {reviewed, total: this.p.review.rows.length}) + (unknown ? t('unknown', {count: unknown}) : '');
  }
  changed(r, field, value) {
    const x = changeAnswer(this.p, r, answer(this.p, r), field, value);
    this.p.answers[r.pointId] = x;
    this.sync();
    this.save({ type: "review", pointId: r.pointId, answer: x });
  }
  sync() {
    if(this.mode==='events') { this.vision.sync(); return; }
    this.savedNotes = {};
    for (const r of this.p.review.rows) {
      const x = answer(this.p, r), n = this.nodes.get(r.pointId), s = reviewStatus(r, x);
      const sid = this.p.review.purpose === 'initial-labeling' ? x.serverId : r.serverId;
      this.savedNotes[r.pointId] = x.note;
      n.card.dataset.status = s;
      for (const { input, field, value } of n.inputs) {
        input.checked = value ? value === "undetermined" ? x.winnerUndetermined : x[field] === value : !!x[field];
        input.disabled = x.deadBallType === "replay" && ["scoringPlayerId", "doubleFaultConfirmed", "extra"].includes(field) || !sid && (field === 'doubleFaultConfirmed' || field === 'deadBallType' && value === 'ace');
      }
      for (const {field,input} of n.labels) if (document.activeElement !== input) input.value=x[field] ?? '';
      if (document.activeElement !== n.note) n.note.value = x.note;
    }
    this.progress();
    this.localize();
    this.search();
  }
  highlight(pid, { reveal = false } = {}) {
    if (this.mode==='events') return;
    const changed = this.highlightedPoint !== pid;
    this.highlightedPoint = pid;
    for (const [id, n] of this.nodes) n.card.classList.toggle("selected", id === pid);
    if (reveal && changed) {
      const card = this.nodes.get(pid)?.card;
      if (!card) return;
      const list = $('review-list'), box = list.getBoundingClientRect(), row = card.getBoundingClientRect();
      if (row.top < box.top + 8 || row.bottom > box.bottom - 8) list.scrollTop += row.top - box.top - 8;
    }
  }
  search() {
    if (this.mode==='events') { this.vision.search(); return; }
    const q = $("search").value.trim().toLowerCase();
    let count = 0;
    for (const r of this.p.review.rows) {
      const n = this.nodes.get(r.pointId), found = !!q && [r.pointId, r.reviewId, r.reason, answer(this.p, r).note].join(" ").toLowerCase().includes(q);
      n.card.classList.toggle("search-match", found);
      if (found) count++;
    }
    $("search-count").textContent = q ? String(count) : "";
  }
}
