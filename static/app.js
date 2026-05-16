const $ = (id) => document.getElementById(id);

const sections = {
  upload: $('upload'),
  progress: $('progress'),
  done: $('done'),
};

function show(name) {
  for (const key of Object.keys(sections)) {
    sections[key].hidden = key !== name;
  }
}

const STEP_LABEL = {
  queued: '待機中...',
  // extracting_audio: '音声抽出中...',   // 旧: Whisper時代
  // transcribing: '文字起こし中...',     // 旧: Whisper時代
  ingesting_srt: 'SRT読み込み中...',
  ai_analyzing: 'AI分析中...',
  cutting_video: '動画カット中...',
  adjusting_srt: '字幕調整中...',
  reading_srt: 'SRT読み込み中...',
  formatting: 'AIで整形中... (30〜60秒)',
  detecting_cuts: 'AIでカット候補を判定中... (30〜60秒)',
  layouting: 'AIで字幕レイアウト調整中... (30〜60秒)',
  detecting_merges: 'AIで結合候補を判定中... (30〜60秒)',
  detecting_splits: 'AIで改行・分割候補を判定中... (30〜60秒)',
  completed: '完了',
};

// --- Mode ---------------------------------------------------------------
let currentMode = 'format';

function getMode() {
  const checked = document.querySelector('input[name="mode"]:checked');
  return checked ? checked.value : 'format';
}

function applyMode(mode) {
  currentMode = mode;
  // モード1 (cut) だけ mp4+SRT。モード2 (format) とモード3 (layout) はSRTのみで
  // 同じドロップゾーンを共用。
  $('dropzone-cut').hidden = mode !== 'cut';
  $('dropzone-format').hidden = mode === 'cut';
  hideError();
  updateStartButton();
}

document.querySelectorAll('input[name="mode"]').forEach((el) => {
  el.addEventListener('change', () => applyMode(getMode()));
});

// --- Slot state ---------------------------------------------------------
const slots = {
  mp4: { file: null, slotEl: $('slot-mp4'), inputEl: $('file-mp4') },
  srt: { file: null, slotEl: $('slot-srt'), inputEl: $('file-srt') },
  'srt-only': {
    file: null,
    slotEl: $('slot-srt-only'),
    inputEl: $('file-srt-only'),
  },
};

function detectKind(file) {
  const name = file.name.toLowerCase();
  if (name.endsWith('.mp4')) return 'mp4';
  if (name.endsWith('.srt')) return 'srt';
  return null;
}

function setSlot(slotKey, file) {
  const s = slots[slotKey];
  s.file = file;
  const nameEl = s.slotEl.querySelector('.name');
  if (file) {
    nameEl.textContent = file.name;
    s.slotEl.classList.add('filled');
  } else {
    nameEl.textContent = nameEl.dataset.empty;
    s.slotEl.classList.remove('filled');
  }
  updateStartButton();
}

function updateStartButton() {
  let ready = false;
  if (currentMode === 'cut') {
    ready = !!(slots.mp4.file && slots.srt.file);
  } else {
    ready = !!slots['srt-only'].file;
  }
  $('start').disabled = !ready;
  if (ready) hideError();
}

function showError(msg) {
  const el = $('upload-error');
  el.textContent = msg;
  el.hidden = false;
}
function hideError() {
  $('upload-error').hidden = true;
}

function handleFilesForMode(files) {
  if (currentMode === 'cut') {
    // 動画自動カット: mp4 + SRT を拡張子でスロット振り分け
    for (const f of files) {
      const kind = detectKind(f);
      if (!kind) {
        showError(`未対応ファイル: ${f.name} (mp4 と srt のみ)`);
        continue;
      }
      setSlot(kind, f);
    }
  } else {
    // モード2 (SRT編集) / モード3 (カット判定): SRTだけ受け付ける
    const srt = Array.from(files).find((f) => detectKind(f) === 'srt');
    const nonSrt = Array.from(files).filter((f) => detectKind(f) !== 'srt');
    if (srt) setSlot('srt-only', srt);
    if (nonSrt.length && !srt) {
      showError('このモードではSRTファイルのみ受け付けます');
    }
  }
}

// --- File pickers -------------------------------------------------------
document.querySelectorAll('.pick').forEach((btn) => {
  const key = btn.dataset.for;
  btn.addEventListener('click', (e) => {
    e.preventDefault();
    slots[key].inputEl.click();
  });
});
slots.mp4.inputEl.addEventListener('change', (e) => {
  if (e.target.files[0]) setSlot('mp4', e.target.files[0]);
});
slots.srt.inputEl.addEventListener('change', (e) => {
  if (e.target.files[0]) setSlot('srt', e.target.files[0]);
});
slots['srt-only'].inputEl.addEventListener('change', (e) => {
  if (e.target.files[0]) setSlot('srt-only', e.target.files[0]);
});

// --- Drag and drop ------------------------------------------------------
['dropzone-cut', 'dropzone-format'].forEach((id) => {
  const zone = $(id);
  ['dragenter', 'dragover'].forEach((ev) =>
    zone.addEventListener(ev, (e) => {
      e.preventDefault();
      zone.classList.add('over');
    }),
  );
  ['dragleave', 'drop'].forEach((ev) =>
    zone.addEventListener(ev, (e) => {
      e.preventDefault();
      zone.classList.remove('over');
    }),
  );
  zone.addEventListener('drop', (e) => {
    handleFilesForMode(Array.from(e.dataTransfer.files));
  });
});

// --- Start / again / open ----------------------------------------------
$('start').addEventListener('click', () => {
  if (currentMode === 'cut') {
    if (!slots.mp4.file || !slots.srt.file) {
      showError('mp4とSRTの両方が必要です');
      return;
    }
    uploadCut(slots.mp4.file, slots.srt.file);
  } else if (currentMode === 'merge') {
    if (!slots['srt-only'].file) {
      showError('SRTファイルが必要です');
      return;
    }
    uploadMerge(slots['srt-only'].file);
  } else if (currentMode === 'split') {
    if (!slots['srt-only'].file) {
      showError('SRTファイルが必要です');
      return;
    }
    uploadSplit(slots['srt-only'].file);
  } else if (currentMode === 'layout') {
    // 後方互換: UIから外したが、API /layout-srt は残置
    if (!slots['srt-only'].file) {
      showError('SRTファイルが必要です');
      return;
    }
    uploadLayout(slots['srt-only'].file);
  } else if (currentMode === 'cut-detect') {
    // 後方互換: UIから外したが、API /detect-cuts は残置
    if (!slots['srt-only'].file) {
      showError('SRTファイルが必要です');
      return;
    }
    uploadCutDetect(slots['srt-only'].file);
  } else {
    // mode === 'format'
    if (!slots['srt-only'].file) {
      showError('SRTファイルが必要です');
      return;
    }
    uploadFormat(slots['srt-only'].file);
  }
});

$('again').addEventListener('click', () => {
  for (const key of Object.keys(slots)) {
    setSlot(key, null);
    slots[key].inputEl.value = '';
  }
  hideError();
  show('upload');
});

$('open').addEventListener('click', async () => {
  const path = $('open').dataset.path || '';
  const qs = path ? `?path=${encodeURIComponent(path)}` : '';
  await fetch(`/open_folder${qs}`, { method: 'POST' });
});

// --- Upload + polling ---------------------------------------------------
async function uploadCut(videoFile, srtFile) {
  show('progress');
  $('step').textContent = 'アップロード中...';

  const form = new FormData();
  form.append('video', videoFile);
  form.append('srt', srtFile);
  const res = await fetch('/upload', { method: 'POST', body: form });
  if (!res.ok) {
    $('step').textContent = `エラー: ${await res.text()}`;
    return;
  }
  const { job_id } = await res.json();
  poll(job_id);
}

async function uploadFormat(srtFile) {
  show('progress');
  $('step').textContent = 'アップロード中...';

  const form = new FormData();
  form.append('srt', srtFile);
  const res = await fetch('/format-srt', { method: 'POST', body: form });
  if (!res.ok) {
    $('step').textContent = `エラー: ${await res.text()}`;
    return;
  }
  const { job_id } = await res.json();
  poll(job_id);
}

async function uploadCutDetect(srtFile) {
  show('progress');
  $('step').textContent = 'アップロード中...';

  const form = new FormData();
  form.append('srt', srtFile);
  const res = await fetch('/detect-cuts', { method: 'POST', body: form });
  if (!res.ok) {
    $('step').textContent = `エラー: ${await res.text()}`;
    return;
  }
  const { job_id } = await res.json();
  poll(job_id);
}

async function uploadLayout(srtFile) {
  show('progress');
  $('step').textContent = 'アップロード中...';

  const form = new FormData();
  form.append('srt', srtFile);
  const res = await fetch('/layout-srt', { method: 'POST', body: form });
  if (!res.ok) {
    $('step').textContent = `エラー: ${await res.text()}`;
    return;
  }
  const { job_id } = await res.json();
  poll(job_id);
}

async function uploadMerge(srtFile) {
  show('progress');
  $('step').textContent = 'アップロード中...';

  const form = new FormData();
  form.append('srt', srtFile);
  const res = await fetch('/merge-srt', { method: 'POST', body: form });
  if (!res.ok) {
    $('step').textContent = `エラー: ${await res.text()}`;
    return;
  }
  const { job_id } = await res.json();
  poll(job_id);
}

async function uploadSplit(srtFile) {
  show('progress');
  $('step').textContent = 'アップロード中...';

  const form = new FormData();
  form.append('srt', srtFile);
  const res = await fetch('/split-srt', { method: 'POST', body: form });
  if (!res.ok) {
    $('step').textContent = `エラー: ${await res.text()}`;
    return;
  }
  const { job_id } = await res.json();
  poll(job_id);
}

async function poll(jobId) {
  while (true) {
    let s;
    try {
      const res = await fetch(`/status/${jobId}`);
      s = await res.json();
    } catch (e) {
      $('step').textContent = `通信エラー: ${e.message}`;
      return;
    }
    if (s.status === 'completed') {
      showDone(s.result);
      return;
    }
    if (s.status === 'failed') {
      $('step').textContent = `エラー: ${s.error || '不明'}`;
      return;
    }
    $('step').textContent = STEP_LABEL[s.step] || '処理中...';
    await new Promise((r) => setTimeout(r, 1000));
  }
}

function fmtDuration(sec) {
  const s = Math.round(sec);
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}分${rem.toString().padStart(2, '0')}秒`;
}

function showDone(r) {
  show('done');
  const completionListWrap = $('completion-list-wrap');
  const cutListWrap = $('cut-list-wrap');
  const mergeListWrap = $('merge-list-wrap');
  const splitListWrap = $('split-list-wrap');
  const downloadsWrap = $('downloads-wrap');
  const nextSteps = $('next-steps');
  completionListWrap.hidden = true;
  cutListWrap.hidden = true;
  mergeListWrap.hidden = true;
  splitListWrap.hidden = true;
  downloadsWrap.hidden = true;
  nextSteps.hidden = true;
  $('completion-list').innerHTML = '';
  $('cut-list').innerHTML = '';
  $('merge-list').innerHTML = '';
  $('split-list').innerHTML = '';
  $('downloads').innerHTML = '';
  $('next-steps-list').innerHTML = '';

  if (r.mode === 'merge') {
    $('stats').innerHTML = `
      <li><span>ブロック数</span><b>${r.block_count}</b></li>
      <li><span>結合候補グループ</span><b>${r.merge_count || 0}</b></li>
      <li><span>出力</span><b>srt_with_merges.srt + merge_instructions_en.txt</b></li>
    `;
    if (Array.isArray(r.merges) && r.merges.length > 0) {
      $('merge-list').innerHTML = r.merges
        .map((m) => {
          const idxs = (m.indices || []).map((i) => `#${i}`).join(' / ');
          const reason = m.reason ? ` — ${escapeHtml(m.reason)}` : '';
          return `<li><span class="idx">${idxs}</span> <span class="reason">を1クリップに結合${reason}</span></li>`;
        })
        .join('');
      mergeListWrap.hidden = false;
    }
    const dlFiles = [
      { label: 'srt_with_merges.srt', path: r.srt_with_merges },
      { label: 'merge_instructions_en.txt', path: r.merge_instructions },
    ];
    $('downloads').innerHTML = dlFiles
      .map(
        (d) =>
          `<a class="download-btn" download="${escapeHtml(d.label)}" href="/download?path=${encodeURIComponent(d.path)}">⬇ ${escapeHtml(d.label)}</a>`,
      )
      .join('');
    downloadsWrap.hidden = false;
    $('next-steps-list').innerHTML = `
      <li><b>srt_with_merges.srt</b> をテキストエディタで開いて <code>[MERGE-START/MID/END]</code> を確認・修正</li>
      <li>不要な MERGE は行ごと削除、追加したい場合は手動で <code>[MERGE-START]</code> 等を追加</li>
      <li>修正済みSRTを Vrew のプロジェクトに読み込み(編集前)</li>
      <li>Vrewエージェントに <b>merge_instructions_en.txt</b> を投入(Step 1: 結合実行 → Step 2: マーカー削除 を順次実行)</li>
      <li>結合実行後のSRTを再エクスポート → <b>モード3b</b> へ</li>
    `;
    nextSteps.hidden = false;
  } else if (r.mode === 'split') {
    $('stats').innerHTML = `
      <li><span>ブロック数</span><b>${r.block_count}</b></li>
      <li><span>改行</span><b>${r.newline_count || 0} 箇所(SRT直接適用済み)</b></li>
      <li><span>[SPLIT] 分割候補</span><b>${r.split_count || 0} ブロック</b></li>
      <li><span>出力</span><b>srt_with_layout.srt + split_instructions_en.txt</b></li>
    `;
    if (Array.isArray(r.splits) && r.splits.length > 0) {
      $('split-list').innerHTML = r.splits
        .map(
          (s) =>
            `<li><span class="idx">#${s.index}</span> <span class="reason">${s.split_count + 1} クリップに分割</span></li>`,
        )
        .join('');
      splitListWrap.hidden = false;
    }
    const dlFiles = [
      { label: 'srt_with_layout.srt', path: r.srt_with_layout },
      { label: 'split_instructions_en.txt', path: r.split_instructions },
    ];
    $('downloads').innerHTML = dlFiles
      .map(
        (d) =>
          `<a class="download-btn" download="${escapeHtml(d.label)}" href="/download?path=${encodeURIComponent(d.path)}">⬇ ${escapeHtml(d.label)}</a>`,
      )
      .join('');
    downloadsWrap.hidden = false;
    $('next-steps-list').innerHTML = `
      <li><b>srt_with_layout.srt</b> をテキストエディタで開いて改行・<code>[SPLIT]</code> を確認・修正</li>
      <li>不要な改行は削除、不要な <code>[SPLIT]</code> はテキストから削除</li>
      <li>修正済みSRTを Vrew のプロジェクトに読み込み</li>
      <li>Vrewエージェントに <b>split_instructions_en.txt</b> を投入(Step 1: 分割実行 → Step 2: マーカー削除 を順次実行)</li>
      <li>レイアウト調整完了 → 仕上げ作業へ</li>
    `;
    nextSteps.hidden = false;
  } else if (r.mode === 'layout') {
    $('stats').innerHTML = `
      <li><span>ブロック数</span><b>${r.block_count}</b></li>
      <li><span>[MERGE] 結合候補</span><b>${r.merge_count || 0} グループ</b></li>
      <li><span>[SPLIT] 分割候補</span><b>${r.split_count || 0} ブロック</b></li>
      <li><span>改行</span><b>SRT内に直接適用済み</b></li>
    `;
    if (Array.isArray(r.merges) && r.merges.length > 0) {
      $('merge-list').innerHTML = r.merges
        .map((m) => {
          const mids = (m.mid_indices || []).map((i) => `#${i}`).join(' / ');
          const midPart = mids ? ` → ${mids}` : '';
          return `<li><span class="idx">#${m.start_index}</span> <span class="reason">${midPart} → #${m.end_index} を1クリップに結合</span></li>`;
        })
        .join('');
      mergeListWrap.hidden = false;
    }
    if (Array.isArray(r.splits) && r.splits.length > 0) {
      $('split-list').innerHTML = r.splits
        .map(
          (s) =>
            `<li><span class="idx">#${s.index}</span> <span class="reason">${s.split_count + 1} クリップに分割</span></li>`,
        )
        .join('');
      splitListWrap.hidden = false;
    }
    // 3つのダウンロードボタン
    const dlFiles = [
      { label: 'srt_with_layout.srt', path: r.srt_with_layout },
      { label: 'merge_instructions_en.txt', path: r.merge_instructions },
      { label: 'split_instructions_en.txt', path: r.split_instructions },
    ];
    $('downloads').innerHTML = dlFiles
      .map(
        (d) =>
          `<a class="download-btn" download="${escapeHtml(d.label)}" href="/download?path=${encodeURIComponent(d.path)}">⬇ ${escapeHtml(d.label)}</a>`,
      )
      .join('');
    downloadsWrap.hidden = false;
    $('next-steps-list').innerHTML = `
      <li><b>srt_with_layout.srt</b> をテキストエディタで開いて、改行・<code>[MERGE-START/MID/END]</code>・<code>[SPLIT]</code> を確認・修正</li>
      <li>修正済みSRTを Vrew のプロジェクトに読み込み(編集前)</li>
      <li>★ Vrewエージェントに <b>merge_instructions_en.txt</b> を投入 → 結合実行</li>
      <li>(必要なら)結合後の状態をVrewから再エクスポートして読み直し</li>
      <li>★ Vrewエージェントに <b>split_instructions_en.txt</b> を投入 → 分割実行</li>
      <li>レイアウト調整完了 → 仕上げ作業へ</li>
    `;
    nextSteps.hidden = false;
  } else if (r.mode === 'cut-detect') {
    $('stats').innerHTML = `
      <li><span>ブロック数</span><b>${r.block_count}</b></li>
      <li><span>[CUT] 候補数</span><b>${r.cut_count}</b></li>
      <li><span>カット率</span><b>${r.reduction_pct}%</b></li>
      <li><span>出力</span><b>srt_with_cuts.srt + vrew_instructions.txt</b></li>
    `;
    if (Array.isArray(r.cuts) && r.cuts.length > 0) {
      $('cut-list').innerHTML = r.cuts
        .map(
          (c) =>
            `<li><span class="idx">#${c.index}</span> <span class="reason">${escapeHtml(c.reason)}</span></li>`,
        )
        .join('');
      cutListWrap.hidden = false;
    }
    $('next-steps-list').innerHTML = `
      <li><b>srt_with_cuts.srt</b> をテキストエディタで開く</li>
      <li><code>[CUT]</code> 行を確認・修正(残したいものは行ごと削除、追加したい場合は手動で <code>[CUT] 理由</code> を追加)</li>
      <li>修正済みSRTを Vrew のプロジェクトに読み込み</li>
      <li>Vrewエージェントに <b>vrew_instructions.txt</b> の内容を貼り付けて実行</li>
    `;
    nextSteps.hidden = false;
  } else if (r.mode === 'format') {
    const cutPct = r.block_count
      ? Math.round((r.cut_count / r.block_count) * 1000) / 10
      : 0;
    $('stats').innerHTML = `
      <li><span>ブロック数</span><b>${r.block_count}</b></li>
      <li><span>( ) AI補完</span><b>${r.completion_count || 0}</b></li>
      <li><span>[CUT] 削除候補</span><b>${r.cut_count} (${cutPct}%)</b></li>
      <li><span>出力</span><b>formatted_with_cuts.srt + cut_instructions_en.txt</b></li>
    `;
    if (Array.isArray(r.completions) && r.completions.length > 0) {
      $('completion-list').innerHTML = r.completions
        .map(
          (c) =>
            `<li><span class="idx">#${c.index}</span> <span class="reason">${c.added.map(escapeHtml).join(' / ')}</span></li>`,
        )
        .join('');
      completionListWrap.hidden = false;
    }
    if (Array.isArray(r.cuts) && r.cuts.length > 0) {
      $('cut-list').innerHTML = r.cuts
        .map(
          (c) =>
            `<li><span class="idx">#${c.index}</span> <span class="reason">${escapeHtml(c.reason)}</span></li>`,
        )
        .join('');
      cutListWrap.hidden = false;
    }
    $('next-steps-list').innerHTML = `
      <li><b>formatted_with_cuts.srt</b> をテキストエディタで開く</li>
      <li>整形結果を確認(<code>( )</code>補完を採用/括弧外し/却下、必要なら強調 <code>「」</code> <code>!</code> を手動追加)</li>
      <li><code>[CUT]</code> 行を確認・修正(残したいものは行ごと削除、追加したい場合は手動で <code>[CUT] 理由</code> を追加)</li>
      <li>修正済みSRTを Vrew のプロジェクトに読み込み(編集前)</li>
      <li>Vrewエージェントに <b>cut_instructions_en.txt</b> の内容を貼り付けて実行</li>
    `;
    nextSteps.hidden = false;
  } else {
    $('stats').innerHTML = `
      <li><span>元の長さ</span><b>${fmtDuration(r.original_duration)}</b></li>
      <li><span>カット後</span><b>${fmtDuration(r.cut_duration)}</b></li>
      <li><span>カット箇所数</span><b>${r.cut_count}</b></li>
      <li><span>削減率</span><b>${r.reduction_pct}%</b></li>
    `;
  }
  $('open').dataset.path = r.output_dir;
}

function escapeHtml(s) {
  return String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

// Init
applyMode(getMode());
