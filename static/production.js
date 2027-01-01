// Shared by both call layouts. Only the server owns a production recording.
const $=id=>document.getElementById(id);
const {translate:t}=window.callUI;
const words={
  start:['高清录制','Record HD','HD 録画','HD 녹화'],
  stop:['停止录制','Stop recording','録画停止','녹화 중지'],
  films:['录像与导出','Recordings & export','録画と書き出し','녹화 및 내보내기'],
  close:['关闭','Close','閉じる','닫기'],
  full:['全屏','Fullscreen','全画面','전체 화면'],
  armed:['等待当前段结束','Finishing current clip','現在の映像の終了待ち','현재 클립 종료 대기'],
  starting:['正在生成新开场','Generating a fresh opening','新規映像を生成中','새 첫 장면 생성 중'],
  awaiting_input:['等待下一条消息开录','Waiting for a new message','次のメッセージから録画','다음 메시지 대기 중'],
  previewIntro:['开场 5 秒仅供预览，从下一条导演指令开始录制','Preview the first 5 seconds. Recording starts with your next direction.','冒頭5秒はプレビューです。次の演出指示から録画します。','첫 5초는 미리보기입니다. 다음 연출 지시부터 녹화합니다.'],
  recording:['录制中','Recording','録画中','녹화 중'],
  stopping:['等待最后一段','Finishing last clip','最後の映像を処理中','마지막 클립 처리 중'],
  joining:['正在拼接','Joining clips','結合中','연결 중'],
  empty:['没有已提交的片段','No committed clips','収録した映像なし','저장된 클립 없음'],
  failed:['失败','Failed','失敗','실패'],
  ready:['已完成','Ready','完了','완료'],
  queued:['排队中','Queued','待機中','대기 중'],
  waiting:['GPU 排队中，空闲后自动开始','Queued for GPU · starts automatically','GPU 待機中・自動開始','GPU 대기 중 · 자동 시작'],
  waitGenerating:['当前正在生成，完成后自动开始','Rendering in progress · starts automatically','生成終了後に自動開始','생성 완료 후 자동 시작'],
  waitRecording:['当前正在录制，结束后自动开始','Recording in progress · starts automatically','録画終了後に自動開始','녹화 종료 후 자동 시작'],
  waitUpload:['正在上传，完成后自动开始','Uploading · starts automatically','アップロード後に自動開始','업로드 후 자동 시작'],
  liftLoading:['正在加载 SelfLift 模型（约 1 分钟）','Loading SelfLift (about 1 minute)','SelfLift 読込中（約1分）','SelfLift 로딩 중 (약 1분)'],
  liftInput:['正在编码原片','Encoding source','元映像をエンコード中','원본 인코딩 중'],
  liftUpscale:['SelfLift 正在放大','SelfLift upscaling','SelfLift 拡大中','SelfLift 확대 중'],
  liftDecode:['正在解码高清画面','Decoding HD frames','HD 映像を復号中','HD 디코딩 중'],
  liftMux:['正在合并原音频','Muxing original audio','音声を結合中','오디오 결합 중'],
  running:['导出中','Exporting','書き出し中','내보내는 중'],
  cancelling:['正在取消','Cancelling','キャンセル中','취소 중'],
  cancelled:['已取消','Cancelled','キャンセル済み','취소됨'],
  cancel:['取消','Cancel','キャンセル','취소'],
  clips:['段','clips','本','클립'],
  redraw:['换 seed 重绘','Redraw with new seeds','シードを変えて再生成','새 시드로 다시 생성'],
  selectAll:['全选','Select all','すべて選択','전체 선택'],
  redrawSelected:['换 seed 重绘选中','Redraw selected','選択部分を再生成','선택 구간 다시 생성'],
  redrawAll:['全部重绘','Redraw all','すべて再生成','전체 다시 생성'],
  redrawHelp:['挂断后生成，保留原片。部分勾选时各段独立沿用原输入，后段不变，接缝可能跳变。全选时连续镜头按新末帧续接。','Runs after hangup and keeps the original. Partial selections reuse each original input independently. Cuts may jump. Select all to reconnect continuous shots.','通話終了後に別録画として生成。一部を選ぶと各区間は元の入力を使うため、つなぎ目がずれる場合があります。全選択なら連続ショットをつなぎ直します。','통화 후 원본을 보존하고 생성합니다. 일부 선택 시 원래 입력을 따로 사용하므로 이음새가 튈 수 있습니다. 전체 선택 시 연속 장면을 다시 연결합니다.'],
  sourceClip:['原段','Original','元の区間','원본'],
  linked:['续接','Linked','連続','연속'],
  currentFilm:['当前整片','Current movie','現在の録画','현재 영상'],
  fullPreview:['预览候选整片','Preview full candidate','候補全体を再生','후보 전체 보기'],
  candidate:['候选','Candidate','候補','후보'],
  accepted:['已采用','Accepted','採用済み','채택됨'],
  accept:['采用替换段并另存','Accept as new recording','別録画として採用','새 녹화로 채택'],
  openVersion:['打开此版本','Open version','この版を開く','버전 열기'],
  retry:['重新尝试','Retry','再試行','재시도'],
  mismatch:['请恢复原录制的引擎配置','Restore the recorded engine settings','録画時のエンジン設定に戻してください','녹화 당시 엔진 설정을 복원하세요'],
  redrawError:['原片已保留，请检查录制素材或引擎','Original kept. Check the recording and engine.','元の録画は保持されています。素材とエンジンをご確認ください。','원본이 유지됩니다. 녹화 자료와 엔진을 확인하세요.'],
  preview:['预览','Preview','プレビュー','미리 보기'],
  save:['下载','Download','ダウンロード','다운로드'],
  original:['原片 MP4','Original MP4','オリジナル MP4','원본 MP4'],
  render:['导出','Export','書き出す','내보내기'],
  output:['输出尺寸','Output size','出力サイズ','출력 크기'],
  keep:['保留原表演','Keep the original performance','元の演技を維持','원래 연기 유지'],
  recommended:['保构图推荐','Recommended for framing','構図重視におすすめ','구도 유지 추천'],
  detail:['CPU 细节增强 (detail)','CPU detail','CPU 細部強調','CPU 세부 보정'],
  fit:['等比补边','Fit with padding','余白で調整','여백 맞춤'],
  slower:['较慢','Slower','時間がかかります','느림'],
  lab:['实验','Experimental','実験的','실험적'],
  rtxRisk:['更锐，皮肤可能变平','Sharper, may smooth skin','肌が滑らかになりすぎる場合あり','피부가 매끈해질 수 있음'],
  nrRisk:['可能变色或起颗粒','May shift colors or add grain','色や粒状感が変化','색상 변화 또는 입자 발생 가능'],
  liftRisk:['较慢，脸部可能变形','Slow, may distort faces','低速、顔が変形する場合あり','느림, 얼굴 변형 가능'],
  rtxMissing:['本机缺少 RTX 环境','RTX environment missing','RTX 環境なし','RTX 환경 없음'],
  toolMissing:['本机缺少兼容的 DLSS 5 运行库','DLSS 5 runtime missing or incompatible','DLSS 5 対応ランタイムなし','호환 DLSS 5 런타임 없음'],
  liftMissing:['本机未配置 SelfLift/外部 3D 升采样','Local SelfLift / external 3D upscaler not configured','SelfLift / 外部 3D 拡大が未設定','로컬 SelfLift / 외부 3D 확대 미설정'],
  nrSize:['DLSS 5 要求原片每边 256–1280 像素','DLSS 5 requires input sides of 256–1280 px','DLSS 5 は入力各辺 256–1280 px のみ','DLSS 5 입력 각 변 256–1280 px 필요'],
  tooLarge:['4× 输出长边超过 4096 像素','4× output exceeds 4096 px','4× 出力が 4096 px 超','4× 출력이 4096 px 초과'],
  unavailable:['不可用原因','Unavailable options','利用できない理由','사용 불가 사유'],
  liftHelp:['外部 3D 升采样仅在本机空闲时运行，耗时长，眼周和肤色可能出现色块。失败时保留原片。','External 3D upscaling runs when idle. It can be slow and leave patches around eyes or skin. The original is kept.','待機時に外部 3D 拡大を実行します。時間がかかり目元や肌に色むらが出る場合があります。元の動画は保持します。','유휴 시 외부 3D 확대를 실행합니다. 오래 걸리며 눈가나 피부에 얼룩이 생길 수 있습니다. 원본은 유지됩니다.'],
  liftFailure:['SelfLift 导出失败，原片已保留。请检查本机适配器和日志。','SelfLift failed. The original is intact. Check the local adapter and log.','SelfLift 失敗。元の動画は保持されています。アダプターとログを確認してください。','SelfLift 실패. 원본은 보존됩니다. 어댑터와 로그를 확인하세요.'],
  second:['再放大 2×','Upscale again 2×','さらに 2× 拡大','다시 2× 확대'],
  secondHelp:['实验 · 放大已完成的 720p 成片，耗时较长，无法还原重算前的动作。','Experimental · Upscales the finished 720p video. Takes longer and keeps any changes to the performance.','実験的 · 720p 完成映像を拡大。時間がかかり、変更後の演技を維持します。','실험적 · 완성된 720p 영상을 확대합니다. 오래 걸리며 변경된 연기를 유지합니다.'],
  resample:['二次采样 + RTX 上采样','Second pass + RTX upscale','再サンプリング + RTX 拡大','재샘플링 + RTX 업스케일'],
  resampling:['正在进行帧间二次采样','Resampling adjacent frames','隣接フレームを再サンプリング中','인접 프레임 재샘플링 중'],
  upscaling:['正在上采样','Upscaling','拡大中','업스케일 중'],
  sampledFallback:['二次采样 + Lanczos 回退','Second pass + Lanczos fallback','再サンプリング + Lanczos で代替','재샘플링 + Lanczos 대체'],
  sampleHelp:['逐段对齐相邻帧，精修亮度细节，再用 RTX 放大 2 倍。保留原声和时长。耗时较长，RTX 不可用时改用 Lanczos。','Align nearby frames within each clip, refine luma and upscale 2× with RTX. Keeps the original audio and timing. Takes longer and falls back to Lanczos if RTX is unavailable.','各クリップの隣接フレームを合わせ、輝度を補正して RTX で 2 倍に拡大します。音声と長さは維持されます。処理に時間がかかり、RTX が使えない場合は Lanczos で代替します。','클립별로 인접 프레임을 정렬해 밝기 디테일을 보정하고 RTX로 2배 확대합니다. 원본 오디오와 길이가 유지됩니다. 시간이 더 걸리며 RTX를 쓸 수 없으면 Lanczos를 사용합니다.'],
  tone:['保留原片色调，仅增强局部细节','Preserve source tone and enhance local detail only','元の色調を保ち、細部のみ強調','원본 색조 유지 및 세부만 보정'],
  toneTag:['保留色调','Source tone','元の色調','원본 색조'],
  nrMissing:['请检查 DLSS5Tool v3.1.7 源码和所选模式的运行库。','Check the DLSS5Tool v3.1.7 source and runtime files for this mode.','DLSS5Tool v3.1.7 のソースと選択したモードのランタイムを確認してください。','DLSS5Tool v3.1.7 소스와 선택한 모드의 런타임 파일을 확인하세요.'],
  nrFailure:['神经渲染未完成，原片已保留。请查看导出日志。','Neural export failed. The original is intact. Check the export log.','ニューラル書き出しに失敗しました。元の動画は保持されています。ログを確認してください。','뉴럴 내보내기에 실패했습니다. 원본은 보존됩니다. 로그를 확인하세요.'],
  nrHelp:['实验 · 需单张 RTX 40 系列显卡。先处理光照和纹理，再放大。可能变色或起颗粒，失败时保留原片。','Experimental · Requires a single RTX 40 GPU. Adjusts lighting and texture before scaling. Colors and grain may change. Keeps the original.','実験的 · RTX 40 シリーズ 1 枚が必要。拡大前に光と質感を調整します。色や粒状感が変わる場合があります。元の動画は保持します。','실험적 · 단일 RTX 40 시리즈 GPU 필요. 확대 전 조명과 질감을 조정합니다. 색과 입자감이 바뀔 수 있습니다. 원본은 유지합니다.'],
  refine:['H3 离线精修 · 重新演绎（实验）','Offline H3 · Reperform (experimental)','H3 オフライン再生成（実験的）','H3 오프라인 재연 (실험적)'],
  latentOnly:['需潜空间录制','Requires a latent recording','潜在空間の録画が必要','잠재 공간 녹화 필요'],
  noProfiles:['本机缺少匹配的 H3 引擎、底模或适配器','No matching H3 engine, base model or adapter','対応する H3 エンジン、モデル、アダプターなし','호환 H3 엔진, 모델 또는 어댑터 없음'],
  nativeOnly:['仅原生尺寸','Native size only','元のサイズのみ','원본 크기만 가능'],
  noGuide:['开场不兼容','Incompatible opening','冒頭が非対応','호환되지 않는 첫 장면'],
  model:['基座模型','Base model','ベースモデル','기본 모델'],
  steps:['采样步数','Sampling steps','ステップ数','샘플링 단계'],
  stepUnit:['步','steps','ステップ','단계'],
  continuity:['潜空间连续性','Latent continuity','潜在空間の連続性','잠재 공간 연속성'],
  chain:['续接新生成的片段','New latent chain','新しいテールを継承','새로 생성된 클립 연결'],
  guided:['从原片首帧续接','Recorded first frame','録画の先頭フレーム','원본 첫 프레임'],
  saved:['复用原片潜空间','Recorded latents','保存テールを再利用','저장된 입력 사용'],
  native:['原生尺寸','Native size','元のサイズ','원본 크기'],
  enqueue:['加入精修队列','Queue render','再生成を予約','렌더링 예약'],
  renderLabel:['精修','Render','再生成','렌더링'],
  finish2x:['精修片 RTX 2×','RTX 2× render','再生成を RTX 2×','렌더링 RTX 2×'],
  refineHelp:['重新演绎：会重新决定动作和取景，声音也可能变化。挂断后用原提示词和种子重算，需大量显存，耗时长。','Recreates motion and framing. Voice may change too. Reuses prompts and seeds after calls end. Slow, with high VRAM use.','動きと構図を再生成します。声も変化する場合があります。通話後、元のプロンプトとシードを使用。時間と VRAM が必要です。','동작과 구도를 다시 결정하며 음성도 바뀔 수 있습니다. 통화 후 원래 프롬프트와 시드를 사용합니다. 시간과 VRAM이 많이 필요합니다.'],
  checking:['正在校验权重','Checking weights','重みを確認中','가중치 확인 중'],
  loading:['正在加载独立引擎','Loading offline engine','エンジンを読み込み中','엔진 로딩 중'],
  generating:['重新生成','Rendering','再生成中','다시 생성 중'],
  encoding:['正在编码','Encoding','エンコード中','인코딩 중'],
  memory:['等待空闲显存','Waiting for free GPU memory','GPU メモリの空き待ち','GPU 메모리 대기 중'],
  releasing:['正在释放待机引擎','Releasing standby engine','待機エンジンを解放中','대기 엔진 해제 중'],
  restoring:['正在恢复 Tela 引擎','Restoring Tela engine','Tela を復元中','Tela 복원 중'],
  restored:['Tela 已恢复待机','Tela standby restored','Tela 待機復帰','Tela 대기 복원 완료'],
  restoreError:['警告：Tela 恢复失败。请管理员检查显存和引擎日志，再重新加载引擎。','Warning: Tela recovery failed. Ask the operator to check VRAM and engine logs before reloading.','Tela 復元失敗。管理者に連絡してください。','Tela 복원 실패. 관리자에게 문의하세요.'],
  offlineBusy:['等待其他离线任务结束','Waiting for another offline job','ほかのオフライン処理の終了待ち','다른 오프라인 작업 완료 대기 중'],
  weightError:['模型或 LoRA 校验失败','Model or adapter verification failed','モデル検証失敗','모델 검증 실패'],
  referenceError:['参考素材缺失或已变更','Reference missing or changed','参照素材が変更済み','참조 자료 변경됨'],
  profileError:['精修引擎加载失败','Offline engine failed to load','エンジンの読み込み失敗','엔진 로드 실패'],
  gpuBusy:['直播或显存占用中，请稍后重试','Live or GPU busy. Retry later.','通話中または GPU 使用中。後で再試行してください。','통화 또는 GPU 사용 중. 나중에 다시 시도하세요.'],
  clip:['片段','Clip','クリップ','클립'],
  average:['平均','Avg.','平均','평균'],
  each:['秒/段','s/clip','秒/本','초/클립'],
  elapsed:['用时','Elapsed','所要時間','소요 시간'],
  estimate:['本机上次生成','Last render here','前回の生成','최근 렌더링'],
  machine:['测试设备为 RTX 4090（24 GB 显存）。','Tested on an RTX 4090 with 24 GB of VRAM.','RTX 4090（VRAM 24 GB）でテスト済み。','RTX 4090(24 GB VRAM)에서 테스트했습니다.'],
  fallback:['已回退至 Lanczos','Used Lanczos fallback','Lanczos で代替','Lanczos 대체'],
  intro:['开始时重建画面，保留角色与场景。仅保存 H3 生成的成片和声音。','Start a fresh shot with the same cast and setting. Save only finished H3 video and audio.','役と設定を保持して新規ショットから開始。H3 の映像と音声のみを保存。','역할과 배경을 유지한 새 장면으로 시작합니다. H3 영상과 소리만 저장합니다.'],
  blank:['通话时点“高清录制”，停止录制后即可分段重绘或导出。','Use Record HD during a call, then stop recording to redraw clips or export.','通話中に HD 録画を開始し、停止後に区間の再生成や書き出しができます。','통화 중 HD 녹화를 시작하고 녹화를 중지하면 구간을 다시 생성하거나 내보낼 수 있습니다.'],
  error:['操作未完成，请检查连接并重试。','Check your connection and try again.','接続を確認して再試行してください。','연결을 확인하고 다시 시도하세요.'],
  exportHelp:['另存成片。推荐 CPU 细节增强 2× 保留构图。固定画布等比补边，4× 较慢。','Saved separately. CPU detail 2× is recommended for framing. Fixed sizes use padding. 4× takes longer.','別に保存。構図の維持には CPU 細部強調 2× がおすすめ。固定サイズは余白で調整し、4× は時間がかかります。','별도 저장합니다. 구도 유지에는 CPU 세부 보정 2×를 권장합니다. 고정 크기는 여백을 추가하고 4×는 오래 걸립니다.'],
  rtxHelp:['通话结束后运行。皮肤可能更平滑，运行失败会回退至 Lanczos。','Runs after calls end. May smooth skin. Falls back to Lanczos on failure.','通話後に実行。肌が滑らかになることがあります。失敗時は Lanczos を使用。','통화 종료 후 실행됩니다. 피부가 매끈해질 수 있으며 실패 시 Lanczos를 사용합니다.'],
};
const tr=key=>t(...(words[key]||[key]));
const live=['armed','starting','awaiting_input','recording','stopping'];
const done=['ready','failed','cancelled','empty'];
const pending=r=>r.status==='joining'||[...(r.exports||[]),...(r.redraws||[])].some(j=>!done.includes(j.status));
const seconds=s=>Math.floor(s/60)+':'+String(Math.floor(s%60)).padStart(2,'0');

function option(title,value,reason){
  const result=new Option(reason?title+' · '+reason:title,value);
  result.disabled=!!reason;
  return result;
}

function canvases({width,height}){
  return [['720p',736,1280],['768p',768,1344],['768x1280',768,1280],['1088p',1088,1920]]
    .map(([preset,w,h])=>[preset,(preset==='768x1280'?'':preset+' · ')+(width>height?h+'×'+w:w+'×'+h)]);
}

function resizeOptions(row){
  const {width,height}=row.result, tools=row.tools||row;
  const reasons=new Set(), options=[];
  const nrSize=Math.min(width,height)<256||Math.max(width,height)>1280;
  function add(mode,preset,title,reason){
    const value=mode==='lanczos'?preset:mode+(preset==='2x'?'':':'+preset);
    const item=option(title,value,reason);
    item.dataset.mode=mode;item.dataset.preset=preset;
    if(reason)reasons.add(reason);
    options.push(item);
  }
  for(const n of [2,4]){
    const preset=n+'x',dim=n+'× · '+width*n+'×'+height*n;
    const limit=n===4&&Math.max(width,height)>1024&&tr('tooLarge');
    add('lanczos',preset,'Lanczos · '+dim,limit);
    add('detail',preset,tr('detail')+' · '+dim+' · '+tr(n===2?'recommended':'slower'),limit);
    if(n===2)add('rtx',preset,'RTX Ultra · '+dim+' · '+tr('rtxRisk'),!tools.rtx&&tr('rtxMissing'));
    if(n===2)add('resample',preset,tr('resample')+' · '+dim+' · '+tr('slower'));
    for(const [mode,name] of [['dlss5','Lanczos'],['dlss5_vsr','RTX VSR']]){
      const reason=limit||(nrSize&&tr('nrSize'))||(!tools[mode]&&tr('toolMissing'));
      add(mode,preset,'DLSS 5 NR + '+name+' · '+dim+(reason?'':' · '+tr('nrRisk')),reason);
    }
    if(n===2)add('selflift',preset,'SelfLift 3D · 2× · '+tr('lab')+(tools.selflift?' · '+tr('liftRisk'):''),
      !tools.selflift&&tr('liftMissing'));
  }
  for(const [preset,title] of canvases(row.result)){
    add('lanczos',preset,'Lanczos · '+title+' · '+tr('fit'));
    if(['720p','1088p'].includes(preset))
      add('detail_fit',preset,tr('detail')+' 2× → '+title+' · '+tr('lab'));
  }
  return {options,reasons:[...reasons]};
}

function button(title,action){
  const node=document.createElement('button');
  node.type='button';node.textContent=title;node.onclick=action;
  return node;
}

function link(url,title){
  const a=document.createElement('a');
  a.href=url+'?download=1';a.download='';a.textContent=title;
  return a;
}

export function installProduction(call){
  const toolbar=document.createElement('div');
  toolbar.id='productionTools';
  toolbar.innerHTML=`
    <button type="button" id="hdRecord" aria-pressed="false"><i></i><span></span></button>
    <button type="button" id="openFilms" aria-haspopup="dialog" aria-controls="films">
      <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="6" width="18" height="15" rx="2"/><path d="M4 3h16M10 10l5 3.5-5 3.5Z"/></svg><span></span>
    </button>
`;
  const history=$('historyPanel'),hud=$('activityHud'),settings=$('settings');
  if(history){
    // Share one pair of controls between the on-stage history and the modal sheet.
    function placeTools(){
      const onStage=hud && !hud.hidden && !hud.classList.contains('folded') && !settings.open;
      const next=onStage ? $('hudFold') : $('conversation');
      if(toolbar.nextElementSibling!==next)next.before(toolbar);
    }
    const placement=new MutationObserver(placeTools);
    placement.observe(settings,{attributes:true,attributeFilter:['open']});
    if(hud)placement.observe(hud,{attributes:true,attributeFilter:['hidden','class']});
    placeTools();
  }else $('libraryBar').append(toolbar);
  document.body.insertAdjacentHTML('beforeend',`
    <dialog id="films" aria-labelledby="filmsTitle">
      <div class="filmHead"><h2 id="filmsTitle"></h2><button type="button" id="closeFilms" autofocus>×</button></div>
      <p id="filmIntro"></p>
      <p role="status" id="filmStatus"></p>
      <div id="filmWorkspace" hidden>
        <select id="filmList"></select>
        <div id="filmSummary"></div>
        <div id="filmEdit" hidden>
          <video id="filmPreview" controls playsinline preload="metadata"></video>
          <p id="clipCaption" role="status"></p>
          <div id="filmOriginal" class="filmRow"></div>
          <details id="filmRedraw" hidden>
            <summary id="redrawTitle"></summary>
            <p id="redrawHelp"></p>
            <label><input type="checkbox" id="redrawCheckAll"> <span id="redrawSelectAll"></span></label>
            <div id="redrawClips"></div>
            <div class="filmRow">
              <button type="button" id="redrawSelected" disabled></button>
              <button type="button" id="redrawAll"></button>
            </div>
            <div id="redrawJobs" aria-live="polite"></div>
          </details>
          <label for="filmSize" id="filmKeep"></label>
          <div class="filmRow"><select id="filmSize" aria-describedby="filmHelp"></select><button type="button" id="exportFilm"></button></div>
          <div id="toneRow" hidden><label><input id="preserveTone" type="checkbox"> <span id="toneLabel"></span></label></div>
          <p id="filmHelp"></p>
          <details id="filmUnavailable" hidden><summary></summary><p></p></details>
          <details id="filmRefine">
            <summary><span id="filmRefineTitle"></span><small id="refineReason"></small></summary>
            <p id="filmRefineHelp"></p>
            <div class="refineFields">
              <label><span id="modelLabel"></span><select id="filmModel"></select></label>
              <label><span id="stepLabel"></span><select id="filmSteps"></select></label>
              <label><span id="sizeLabel"></span><select id="renderSize"></select></label>
              <label><span id="continuityLabel"></span><select id="filmContinuity"></select></label>
            </div>
            <p id="profileEstimate"></p>
            <div class="filmRow"><span id="profileInfo"></span><button type="button" id="refineFilm"></button></div>
          </details>
          <div id="filmExports"></div>
        </div>
      </div>
    </dialog>`);
  const dialog=$('films'), preview=$('filmPreview'), list=$('filmList'), size=$('filmSize');
  const record=$('hdRecord'), films=$('openFilms');
  const model=$('filmModel'), steps=$('filmSteps'), renderSize=$('renderSize'), continuity=$('filmContinuity');
  let active=null, chosen=null, busy=false, timer=0, serial=0, error='', rows=[];
  let playing='',profileRequest=0;
  function label(id,key){
    const node=$(id);
    node.title=tr(key);node.setAttribute('aria-label',node.title);
    const span=node.querySelector('span');
    if(span)span.textContent=node.title;
  }
  function labels(){
    label('openFilms','films');label('closeFilms','close');
    label('filmList','films');label('filmSize','output');
    $('filmsTitle').textContent=tr('films');
    $('filmIntro').textContent=tr('intro');
    $('exportFilm').textContent=tr('render');
    $('toneLabel').textContent=tr('tone');
    $('filmKeep').textContent=tr('keep');
    $('filmUnavailable').querySelector('summary').textContent=tr('unavailable');
    for(const [id,key] of Object.entries({redrawTitle:'redraw',redrawHelp:'redrawHelp',redrawSelectAll:'selectAll',
      redrawSelected:'redrawSelected',redrawAll:'redrawAll',filmRefineTitle:'refine',filmRefineHelp:'refineHelp',modelLabel:'model',
      stepLabel:'steps',sizeLabel:'output',continuityLabel:'continuity',refineFilm:'enqueue'}))$(id).textContent=tr(key);
    paint();
  }
  function paint(){
    const {sid,changing}=call;
    const on=!!active&&active.sid===sid;
    record.disabled=busy||!sid||changing||active?.status==='stopping';
    $('exportFilm').disabled=busy||!size.selectedOptions.length||size.selectedOptions[0].disabled;
    $('refineFilm').disabled=busy||model.disabled||!model.value||!steps.value;
    record.setAttribute('aria-pressed',String(on));
    record.dataset.elapsed=on&&active.status==='recording'?seconds(active.seconds):'';
    label('hdRecord',on?'stop':'start');
    record.title=on?tr('stop')+' · '+tr(active.status):tr('start')+' · '+tr(call.director?'previewIntro':'intro');
    if(call.director||record.hasAttribute('data-director-preview'))
      record.toggleAttribute('data-director-preview',!!call.director&&on&&active.status==='awaiting_input');
    if(on){
      record.querySelector('span').textContent=active.status==='recording'?
        tr('stop')+' '+record.dataset.elapsed:tr(active.status);
    }
    films.dataset.pending=String(rows.some(pending));
  }
  class MissingRuntime extends Error {}
  async function request(url,body){
    const headers={'Content-Type':'application/json'};
    if(call.attachment&&url.startsWith('/api/sessions/'))headers['X-H3-Attachment']=call.attachment;
    const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),10000);
    try{
      const res=await fetch(url,{method:body?'POST':'GET',body:body?JSON.stringify(body):undefined,
        headers,cache:'no-store',signal:controller.signal});
      if(!res.ok){
        const reason=res.headers.get('X-H3-Export-Error');
        if(reason==='dlss5-runtime')throw new MissingRuntime('nrMissing');
        if(reason==='selflift-runtime')throw new MissingRuntime('liftMissing');
        throw Error(tr('error'));
      }
      return await res.json();
    }finally{clearTimeout(timeout)}
  }
  function show(url){
    if(url===playing)return;
    $('clipCaption').textContent='';
    preview.pause();playing=url;
    if(url)preview.src=url;
    else{preview.removeAttribute('src');preview.load()}
  }
  function actions(url,original=false){
    return [button(tr('preview'),()=>{show(url);preview.play().catch(()=>{});preview.scrollIntoView({block:'nearest'})}),
            link(url,tr('save')+(original?' '+tr('original'):''))];
  }
  function estimate(){
    if(model.disabled)return;
    const native=rows.find(r=>r.id===chosen)?.native_size;
    const prior=rows.flatMap(r=>r.exports).filter(j=>j.status==='ready'&&j.seconds_per_clip&&
      j.options.model===model.value&&j.options.steps===+steps.value&&j.options.preset===renderSize.value&&
      j.options.continuity===continuity.value&&(renderSize.value!=='source'||j.width+'x'+j.height===native))
      .sort((a,b)=>b.finished-a.finished)[0];
    $('profileEstimate').textContent=prior?
      tr('estimate')+' · '+prior.seconds_per_clip.toFixed(1)+' '+tr('each'):tr('machine');
  }
  async function loadProfiles(row){
    const epoch=++profileRequest;
    $('filmRefine').open=false;
    const sizes=canvases(row.result).filter(([id])=>id!=='1088p');
    sizes.push(['source',tr('native')+' · '+row.native_size.replace('x','×')]);
    renderSize.replaceChildren(...sizes.map(([id,title])=>new Option(title,id)));
    for(const field of [model,steps,renderSize,continuity]){
      field.disabled=true;
      if(field!==renderSize)field.replaceChildren();
    }
    $('profileEstimate').textContent=$('profileInfo').textContent=$('profileInfo').title='';
    const reason=$('refineReason');
    reason.textContent=row.handoff==='latent'?'…':tr('latentOnly');
    let choices=[];
    if(row.handoff==='latent'){
      try{choices=await request('/api/recordings/'+row.id+'/profiles')}
      catch{choices=null}
      if(epoch!==profileRequest||chosen!==row.id)return;
      reason.textContent=!choices?tr('error'):choices.length?'':tr('noProfiles');
    }
    if(!choices?.length){
      for(const field of [model,steps])field.add(new Option('—',''));
      for(const item of renderSize.options)item.disabled=true;
      $('profileInfo').textContent=sizes.map(([,title])=>title).join(' / ');
      for(const mode of ['chain','guided','saved'])continuity.add(option(tr(mode),mode,reason.textContent));
      continuity.selectedIndex=0;
      paint();
      return;
    }
    for(const field of [model,steps,renderSize,continuity])field.disabled=false;
    model.replaceChildren(...choices.map(x=>new Option(x.name,x.model)));
    continuity.onchange=estimate;
    renderSize.onchange=()=>{
      const previous=continuity.value;
      continuity.replaceChildren(new Option(tr('chain'),'chain'));
      continuity.add(option(tr('guided'),'guided',!row.can_guide&&tr('noGuide')));
      continuity.add(option(tr('saved'),'saved',renderSize.value!=='source'&&tr('nativeOnly')));
      if([...continuity.options].some(item=>!item.disabled&&item.value===previous))continuity.value=previous;
      estimate();
    };
    model.onchange=()=>{
      const profiles=choices.find(x=>x.model===model.value).profiles;
      steps.replaceChildren(...profiles.map(p=>new Option(p.steps+' '+tr('stepUnit'),String(p.steps))));
      steps.onchange=()=>{
        const p=profiles.find(x=>x.steps===+steps.value);
        $('profileInfo').textContent=p.family.toUpperCase()+' · Turbo '+p.steps+' · Euler · shift '+p.shift;
        $('profileInfo').title=p.adapter+' · '+p.lora_mode;
        estimate();
      };
      steps.onchange();
    };
    model.onchange();renderSize.onchange();paint();
  }
  function secondPass(job,tools){
    const box=document.createElement('details'), title=document.createElement('summary');
    const select=document.createElement('select'), help=document.createElement('p');
    box.className='secondPass';
    title.textContent=tr('second')+' · '+job.width*2+'×'+job.height*2;
    help.textContent=tr('secondHelp');
    select.setAttribute('aria-label',tr('second'));
    const vsr='DLSS 5 NR + RTX VSR', missing=!tools.dlss5_vsr&&tr('toolMissing');
    select.replaceChildren(new Option('Lanczos','lanczos'),new Option(tr('detail'),'detail'),
      option('RTX Ultra · '+tr('rtxRisk'),'rtx',!tools.rtx&&tr('rtxMissing')),
      option(vsr+' · '+tr('nrRisk'),'dlss5_vsr',missing),
      option(vsr+' · '+tr('toneTag'),'dlss5_vsr:tone',missing));
    const submit=button(tr('second'),()=>run(()=>{
      const [mode,tone]=select.value.split(':');
      return request('/api/exports/'+job.id+'/upscale',tone?{mode,preserve_tone:true}:{mode});
    }));
    box.append(title,help,select,submit);
    return box;
  }
  function playClip(rid,index){
    show('/api/recordings/'+rid+(index?'/clips/'+index:'/video'));
    const seed=rows.find(row=>row.id===rid)?.clips?.[index-1]?.seed;
    $('clipCaption').textContent=[tr(rid===chosen?'sourceClip':'candidate'),rid.slice(0,6),
      index&&'#'+index,seed!=null&&'seed '+seed].filter(Boolean).join(' · ');
    preview.currentTime=0;
    preview.play().catch(()=>{});
    preview.scrollIntoView({block:'nearest'});
  }
  function redraw(rid,indices){
    return run(()=>request('/api/recordings/'+rid+'/redraws',{indices}));
  }
  function openVersion(rid,accept=false){
    return run(async()=>{
      if(accept)await request('/api/redraws/'+rid+'/accept',{});
      chosen=rid;
      $('filmRedraw').open=false;
      dialog.scrollTop=0;
    });
  }
  function renderRedraw(row){
    const panel=$('filmRedraw'), clips=$('redrawClips'), check=$('redrawCheckAll');
    panel.hidden=!row.clips?.length;
    if(panel.hidden)return;
    const jobs=row.redraws||[], locked=jobs.some(j=>!done.includes(j.status));
    const boxes=()=>[...clips.querySelectorAll('input')];
    const selected=()=>boxes().filter(b=>b.checked).map(b=>+b.value);
    function sync(){
      const n=selected().length;
      check.checked=n===row.clips.length;
      check.indeterminate=n>0&&!check.checked;
      $('redrawSelected').disabled=locked||!n;
      $('redrawAll').disabled=locked;
    }
    if(clips.dataset.id!==row.id){
      clips.dataset.id=row.id;
      clips.replaceChildren(...row.clips.map(c=>{
        const line=document.createElement('div'), label=document.createElement('label');
        const box=document.createElement('input');
        box.type='checkbox';box.value=c.index;
        const text=document.createElement('span');
        label.append(box,text);
        line.append(label,button(tr('sourceClip'),()=>playClip(row.id,c.index)));
        return line;
      }));
    }
    row.clips.forEach((c,i)=>{
      const line=clips.children[i], name=line.querySelector('span'), play=line.querySelector('button');
      const linked=['first_frame','latent','video'].includes(c.handoff);
      const title=['#'+c.index,c.seconds.toFixed(2)+' s','seed '+c.seed,linked&&tr('linked')].filter(Boolean).join(' · ');
      if(name.textContent!==title)name.textContent=title;
      if(play.textContent!==tr('sourceClip'))play.textContent=tr('sourceClip');
    });
    check.onchange=()=>{for(const box of boxes())box.checked=check.checked;sync()};
    clips.onchange=sync;
    $('redrawSelected').onclick=()=>redraw(row.id,selected());
    $('redrawAll').onclick=()=>redraw(row.id,'all');
    sync();
    const section=$('redrawJobs');
    const key=JSON.stringify([row.id,document.documentElement.lang,jobs.map(j=>[j.id,j.status,j.stage,j.completed,j.accepted])]);
    if(section.dataset.key===key)return;
    section.dataset.key=key;
    section.replaceChildren(...jobs.map(job=>{
      const line=document.createElement('div'), status=document.createElement('span');
      line.className='filmRow job';line.dataset.redraw=job.id;
      const stage=job.status==='running'&&words[job.stage]?job.stage:
        job.status==='waiting'&&['memory','offlineBusy'].includes(job.stage)?job.stage:job.status;
      const title=job.accepted?'accepted':job.status==='ready'?'candidate':stage;
      status.textContent=[tr(title),job.id.slice(0,6),'#'+job.options.indices.join(', '),
        !done.includes(job.status)&&job.completed+'/'+job.total,
        job.status==='failed'&&tr(({ProfileMismatch:'mismatch',ChangedReference:'referenceError'})[job.error]||'redrawError'),
        job.error].filter(Boolean).join(' · ');
      line.append(status);
      const url='/api/redraws/'+job.id;
      if(job.status==='ready'){
        line.append(button(tr('fullPreview'),()=>playClip(job.candidate)));
        const pairs=document.createElement('div');
        pairs.className='redrawPairs';
        for(const {index,seed} of job.seeds){
          const pair=document.createElement('div');
          pair.append(button(tr('sourceClip')+' #'+index,()=>playClip(row.id,index)),
            button(tr('candidate')+' #'+index+' · '+seed,()=>playClip(job.candidate,index)));
          pairs.append(pair);
        }
        line.append(pairs,button(tr(job.accepted?'openVersion':'accept'),
          ()=>openVersion(job.candidate,!job.accepted)));
      }else if(!done.includes(job.status)){
        line.append(button(tr('cancel'),()=>run(()=>request(url+'/cancel',{}))));
      }else if(!locked){
        line.append(button(tr('retry'),()=>redraw(row.id,job.options.indices)));
      }
      return line;
    }));
  }
  function renderJobs(row){
    const section=$('filmExports');
    const tools=row.tools||row;
    const key=JSON.stringify([row.id,document.documentElement.lang,tools.rtx,tools.dlss5_vsr]);
    if(section.dataset.list!==key){
      section.dataset.list=key;
      section.replaceChildren();
    }
    // Polls can arrive while a native clip picker is open. Keep its node
    // and the current movie intact as newer exports and previews arrive.
    const existing=new Map([...section.children].map(line=>[line.dataset.job,line]));
    const sourceRenders=new Map(row.exports.filter(j=>j.options.mode==='refine'&&j.options.preset==='source')
      .reverse().map((j,i)=>[j.id,tr('renderLabel')+' #'+(i+1)]));
    const hd=new Map(row.exports.filter(j=>j.options.preset==='720p'&&['refine','lanczos'].includes(j.options.mode))
      .reverse().map((j,i)=>[j.id,'720p #'+(i+1)]));
    for(const [index,job] of row.exports.entries()){
      let line=existing.get(job.id);
      if(!line){
        line=document.createElement('div');
        line.className='filmRow job';
        line.dataset.job=job.id;
        line.append(document.createElement('span'));
        section.insertBefore(line,section.children[index]||null);
      }
      existing.delete(job.id);
      const text=line.firstElementChild;
      const offline=job.options.mode==='refine';
      const queueStage=({generating:'waitGenerating',recording:'waitRecording',upload:'waitUpload',memory:'memory',offlineBusy:'offlineBusy'})[job.stage];
      const action=job.stage==='restoring'?'restoring':job.status==='waiting'?(queueStage||'waiting'):
        (job.status==='running'&&words[job.stage]?job.stage:job.status);
      const finish={detail:tr('detail'),detail_fit:tr('detail')+' 2× → '+tr('fit'),rtx:'RTX Ultra',
        resample:tr('resample'),selflift:'SelfLift 3D',dlss5:'DLSS 5 NR + Lanczos',dlss5_vsr:'DLSS 5 NR + RTX VSR'};
      const method=offline?[(job.profile?.name||job.options.model),job.options.steps+' '+tr('stepUnit'),
        tr(job.options.continuity)].join(' · '):
        (job.fallback?tr(job.method==='resample_lanczos'?'sampledFallback':'fallback'):finish[job.options.mode]||job.options.mode.toUpperCase());
      const reason=({WeightMismatch:'weightError',WeightsUnavailable:'weightError',ChangedReference:'referenceError',
          OfflineEngineError:'profileError',ProfileMismatch:'weightError',YieldGPU:'gpuBusy'})[job.error]||
        (job.status==='failed'&&job.options.mode==='selflift'?'liftFailure':null)||
        (job.status==='failed'&&job.options.mode.startsWith('dlss5')?'nrFailure':null);
      const parent=job.options.render_id||job.id;
      const origin=sourceRenders.get(parent)||hd.get(parent);
      const showProgress=job.status==='running'&&job.progress>0&&!['releasing','restoring','liftLoading'].includes(action);
      const summary=[origin,job.width+'×'+job.height,method,job.options.preserve_tone&&tr('toneTag'),tr(action),
        action==='generating'&&job.completed+'/'+job.total,
        action==='generating'&&job.seconds_per_clip&&tr('average')+' '+job.seconds_per_clip.toFixed(1)+' '+tr('each'),
        job.status==='ready'&&Number.isFinite(job.elapsed_s)&&tr('elapsed')+' '+job.elapsed_s.toFixed(1)+' s',
        !done.includes(job.status)&&Number.isFinite(job.created)&&tr('elapsed')+' '+Math.max(0,Math.floor(Date.now()/1000-job.created))+' s',
        reason?tr(reason):job.error||(showProgress?job.progress+'%':''),
        job.engine_cycle?.restore_error?tr('restoreError'):job.engine_cycle?.restored&&tr('restored')].filter(Boolean).join(' · ');
      if(job.engine_cycle?.restore_error)text.setAttribute('role','alert');
      if(text.textContent!==summary)text.textContent=summary;
      if(!line.dataset.status||done.includes(line.dataset.status)!==done.includes(job.status)){
        if(offline&&job.status==='ready'&&line.dataset.status)estimate();
        for(const control of line.querySelectorAll('button,progress,a'))control.remove();
        if(job.status==='ready'){
          text.after(...actions('/api/exports/'+job.id+'/video'));
          if(sourceRenders.has(job.id)){
            const finish=button(tr('finish2x'),()=>run(()=>request('/api/exports/'+job.id+'/upscale',{})));
            finish.className='finish2x';
            if(!tools.rtx){finish.disabled=true;finish.textContent+=' · '+tr('rtxMissing')}
            line.append(finish);
          }
          if(hd.has(job.id))line.append(secondPass(job,tools));
        }
        else if(!done.includes(job.status)){
          const progress=document.createElement('progress');
          progress.max=100;
          text.after(progress,button(tr('cancel'),()=>run(()=>request('/api/exports/'+job.id+'/cancel',{}))));
        }
      }
      line.dataset.status=job.status;
      const progress=line.querySelector('progress');
      if(progress){
        if(showProgress)progress.value=job.progress;
        else progress.removeAttribute('value');
      }
      if(job.previews){
        let choose=line.querySelector(':scope > select');
        if(!choose){
          choose=document.createElement('select');
          choose.setAttribute('aria-label',tr('clip'));
          choose.add(new Option(tr('preview')+' · '+tr('clip'),''));
          choose.onchange=()=>{
            if(!choose.value)return;
            show('/api/exports/'+job.id+'/clips/'+choose.value);
            preview.play().catch(()=>{});preview.scrollIntoView({block:'nearest'});
            choose.value='';
          };
          line.append(choose);
        }
        for(let n=choose.length;n<=job.previews;n++)choose.add(new Option(tr('clip')+' '+n,n));
      }
    }
    for(const line of existing.values())line.remove();
  }
  function render(){
    paint();
    if(!dialog.open)return;
    $('filmStatus').textContent=error||(rows.length?'':tr('blank'));
    $('filmWorkspace').hidden=!rows.length;
    if(!rows.length){show('');return}
    const row=rows.find(x=>x.id===chosen)||rows.find(x=>!x.redraw||x.redraw.accepted)||rows[0];
    const changed=chosen!==row.id||list.dataset.active!==row.id;
    chosen=row.id;
    const signature=JSON.stringify(rows.map(r=>[r.id,r.count,r.status,r.redraw?.accepted,document.documentElement.lang]));
    if(signature!==list.dataset.signature){
      list.dataset.signature=signature;
      list.replaceChildren(...rows.map(r=>new Option([new Date(r.created*1000).toLocaleString(),
        r.redraw&&tr(r.redraw.accepted?'accepted':'candidate'),r.id.slice(0,6),tr(r.status)].filter(Boolean).join(' · '),r.id)));
    }
    if(list.value!==chosen)list.value=chosen;
    const meta=row.result;
    const unit=row.count===1&&document.documentElement.lang==='en'?'clip':tr('clips');
    $('filmSummary').textContent=[row.count+' '+unit,meta?row.seconds.toFixed(2)+' s':seconds(row.seconds),
      meta&&meta.width+'×'+meta.height,meta&&'24 fps',tr(row.status),row.error].filter(Boolean).join('  ·  ');
    $('filmEdit').hidden=!meta;
    if(changed){show('');list.dataset.active=row.id}
    if(!meta)return;
    const original='/api/recordings/'+row.id+'/video';
    if(!playing)show(original);
    const media=JSON.stringify([original,row.tools,meta.width,meta.height,row.handoff,row.can_guide,row.redraw,row.clips?.length]);
    if(changed||size.dataset.media!==media){
      const previous=!changed&&size.value;
      size.dataset.media=media;
      const controls=actions(original,!row.redraw);
      if(row.clips?.length)controls[0].textContent=tr('currentFilm');
      $('filmOriginal').replaceChildren(...controls);
      if(row.redraw){
        const parent=row.redraw.source;
        $('filmOriginal').prepend(button(tr('original')+' · '+parent.slice(0,6),()=>openVersion(parent)));
        if(!row.redraw.accepted)$('filmOriginal').append(button(tr('accept'),()=>openVersion(row.id,true)));
      }
      if(window.h3Account==='guest')return;
      loadProfiles(row);
      const {options,reasons}=resizeOptions(row);
      size.replaceChildren(...options);
      if(previous)size.value=previous;
      $('filmUnavailable').hidden=!reasons.length;
      $('filmUnavailable').querySelector('p').textContent=reasons.join('\n');
      size.onchange();
    }
    renderRedraw(row);
    renderJobs(row);
  }
  function schedule(){
    clearTimeout(timer);
    if(dialog.open||active||rows.some(pending))
      timer=setTimeout(refresh,active||dialog.open?1000:3000);
  }
  async function refresh(){
    const epoch=++serial;
    try{
      const result=await request('/api/recordings');
      if(epoch!==serial)return;
      rows=result;
      active=rows.find(r=>r.sid===call.sid&&live.includes(r.status))||null;
      // A reload can interrupt the gap between arming and /roll. A freshly
      // attached view never replays old segments. /roll is idempotent.
      if(!busy&&active?.status==='armed'&&call.attachment){
        const sid=call.sid;
        const resumed=await request('/api/sessions/'+sid+'/recordings/'+active.id+'/roll',{});
        if(epoch!==serial||sid!==call.sid)return;
        active=resumed;
      }
      render();
    }catch{if(epoch===serial&&dialog.open)$('filmStatus').textContent=tr('error')}
    finally{if(epoch===serial)schedule()}
  }
  async function run(fn){
    if(busy)return;
    busy=true;error='';++serial;clearTimeout(timer);paint();
    try{await fn()}
    catch(exc){error=tr(exc instanceof MissingRuntime?exc.message:'error');if(!dialog.open)dialog.showModal()}
    finally{busy=false;paint();await refresh()}
  }
  record.onclick=()=>run(async()=>{
    const sid=call.sid;
    if(!sid)return;
    const base='/api/sessions/'+sid+'/recordings';
    if(active){
      chosen=active.id;
      await request(base+'/'+active.id+'/stop',{});
      if(!dialog.open)dialog.showModal();
      return;
    }
    const preview=call.director;
    const boundary=call.boundary();
    try{
      const row=await request(base+'?after_current=true',{});
      if(sid!==call.sid)return;
      active=row;chosen=row.id;
      call.adopt(row.revision);
      paint();
      await boundary;
      const roll=preview&&call.director?'/roll?director_preview=1':'/roll';
      if(sid===call.sid)active=await request(base+'/'+row.id+roll,{});
    }finally{await boundary;call.release()}
  });
  size.onchange=()=>{
    const neural=size.value.startsWith('dlss5');
    $('toneRow').hidden=!neural;
    const help={resample:'sampleHelp',rtx:'rtxHelp',selflift:'liftHelp'};
    $('filmHelp').textContent=tr(neural?'nrHelp':help[size.value]||'exportHelp');
    paint();
  };
  $('exportFilm').onclick=()=>run(async()=>{
    const item=size.selectedOptions[0];
    if(!chosen||!item||item.disabled)return;
    const {preset,mode}=item.dataset;
    const options={preset,mode};
    if(mode.startsWith('dlss5')&&$('preserveTone').checked)options.preserve_tone=true;
    await request('/api/recordings/'+chosen+'/exports',options);
  });
  $('refineFilm').onclick=()=>run(async()=>{
    if(!chosen||!model.value||!steps.value)return;
    await request('/api/recordings/'+chosen+'/exports',{mode:'refine',preset:renderSize.value,
      model:model.value,steps:+steps.value,continuity:continuity.value});
    $('filmRefine').open=false;
  });
  films.onclick=()=>{
    if(model.disabled)size.dataset.media='';
    error='';labels();dialog.showModal();refresh();
  };
  $('closeFilms').onclick=()=>dialog.close();
  dialog.addEventListener('close',()=>{show('');schedule()});
  for(const type of ['play','pause','ended'])preview.addEventListener(type,()=>call.preview(!preview.paused));
  list.onchange=()=>{chosen=list.value;render()};
  new MutationObserver(()=>{size.dataset.media='';labels();render()}).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});
  labels();
  return {attach(){active=null;chosen=null;rows=[];show('');paint();refresh()},paint};
}
