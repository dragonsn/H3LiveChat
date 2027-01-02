// Static labels are bound once, before the call starts. Never scan live dialogue,
// device names, prompt text or user-entered content for translations.
window.callUI = (() => {
  // Each entry is [English, Japanese, Korean, optional Cantonese]. The key is the Chinese label.
  const labels = {
    "Tela RelayVSR · 实验性、串行、较慢": ["Tela RelayVSR · experimental, serial, slower", "Tela RelayVSR · 実験的・直列・低速", "Tela RelayVSR · 실험적, 직렬, 느림"],
    "实验性串行 · Tela RelayVSR 2×（较慢）": ["Experimental serial · Tela RelayVSR 2× (slower)", "実験的・直列 · Tela RelayVSR 2×（低速）", "실험적 직렬 · Tela RelayVSR 2× (느림)"],
    "RelayVSR 细节（0–1）": ["RelayVSR detail (0–1)", "RelayVSR ディテール（0–1）", "RelayVSR 디테일 (0–1)"],
    "RelayVSR 关键帧间隔": ["RelayVSR keyframe interval", "RelayVSR キーフレーム間隔", "RelayVSR 키프레임 간격"],
    "RelayVSR 种子": ["RelayVSR seed", "RelayVSR シード", "RelayVSR 시드"],
    "设置已确认，下一段将使用新参数；实验性串行增强较慢": ["Settings confirmed. The next clip uses the new values; experimental serial enhancement is slower.", "設定を確認しました。次の映像に新しい値を適用します。実験的な直列処理は低速です。", "설정 확인됨. 다음 구간에 새 값을 적용합니다. 실험적 직렬 향상은 느립니다."],
    "实验性、串行、较慢。每段由 Tela 原生 RelayVSR 完成 2× 增强和编码后才播放并开始下一段。失败时暂停并重试；关闭总开关可播放原片。修改参数后下一段重新增强，旧参数文件不会冒充新结果。": ["Experimental, serial and slower. Tela completes native RelayVSR 2× enhancement and encoding before playback and the next render. Failures pause and retry; disable enhancement to play originals. Changed parameters rebuild the next selection; old settings cannot substitute for the requested result.", "実験的・直列・低速。Tela のネイティブ RelayVSR が各映像を 2× 高画質化して保存してから再生し、次を生成します。失敗時は停止して再試行します。設定変更後は次の映像を再処理します。", "실험적 직렬 처리로 느립니다. Tela의 기본 RelayVSR로 각 구간을 2× 향상하고 인코딩한 후 재생하고 다음 구간을 생성합니다. 실패하면 일시 중지하고 재시도합니다. 값을 바꾸면 다음 구간을 다시 처리합니다."],
    "人像质感": ["Portrait finish", "ポートレート補正", "인물 보정", "人像質感"],
    "柔化油光": ["Soften shine", "テカリを抑える", "윤기 완화", "柔化油光"],
    "柔光与细节": ["Soft light and detail", "柔らかな光と質感", "부드러운 빛과 질감", "柔光與細節"],
    "仅调整通话显示，保留原片": ["Display only. Original clips stay unchanged.", "通話画面のみ補正し、原本は変更しません", "통화 화면에만 적용되며 원본은 유지됩니다", "僅調整通話顯示，保留原片"],
    "等待清晰的正面人像": ["Waiting for a clear face", "顔がはっきり映るまで待機中", "얼굴이 선명하게 보일 때까지 대기 중", "等待清晰的正面人像"],
    "正在调整人像，原片保持不变": ["Portrait finish active. Original clips stay unchanged.", "ポートレート補正中。原本は変更しません", "인물 보정 중이며 원본은 유지됩니다", "正在調整人像，原片保持不變"],
    "正在定位人像，播放原片": ["Locating the face. Showing the original.", "顔を検出中。原本を表示しています", "얼굴을 찾는 동안 원본을 표시합니다", "正在定位人像，播放原片"],
    "人像定位不可用，播放原片": ["Face detection unavailable. Showing the original.", "顔検出を利用できないため原本を表示します", "얼굴 감지를 사용할 수 없어 원본을 표시합니다", "人像定位不可用，播放原片"],
    "实时增强显示期间暂停人像调整": ["Portrait finish pauses while Live DLSS 5 is displayed.", "リアルタイム DLSS 5 表示中は補正を一時停止します", "실시간 DLSS 5 표시 중 인물 보정이 일시 정지됩니다", "即時增強顯示期間暫停人像調整"],
    "设备处理较慢，本段播放原片": ["Processing is slow. Showing the original clip.", "処理が遅いため、この区間は原本を表示します", "처리가 느려 이 구간은 원본을 표시합니다", "裝置處理較慢，本段播放原片"],
    "优先缓冲视频，播放原片": ["Buffering video first. Showing the original.", "動画の読み込みを優先し、原本を表示します", "영상 버퍼링을 우선해 원본을 표시합니다", "優先緩衝視訊，播放原片"],
    "实时 DLSS 5 增强": ["Live DLSS 5", "リアルタイム DLSS 5", "실시간 DLSS 5", "即時 DLSS 5 增強"],
    "画质预设": ["Quality preset", "画質プリセット", "화질 프리셋", "畫質預設"],
    "轻": ["Light", "弱", "약", "輕"],
    "标准": ["Standard", "標準", "표준", "標準"],
    "自然": ["Natural", "ナチュラル", "자연스럽게", "自然"],
    "强": ["Strong", "強", "강", "強"],
    "增强细调": ["Fine-tune enhancement", "画質の微調整", "세부 조정", "增強微調"],
    "局部色调": ["Local tone", "局所トーン", "부분 색조", "局部色調"],
    "局部结构": ["Local structure", "局所構造", "부분 구조", "局部結構"],
    "保留原色": ["Preserve tone", "元の色調を保持", "원래 색조 유지", "保留原色"],
    "放大倍率": ["Scale", "倍率", "배율", "放大倍數"],
    "放大方式": ["Upscaler", "拡大方式", "확대 방식", "放大方式"],
    "增强参数无效": ["Invalid options", "設定が無効です", "잘못된 설정", "增強設定無效"],
    "调整中，播放原片": ["Applying · original video", "調整中 · 元の映像", "조정 중 · 원본 재생", "調整中，播放原片"],
    "正在增强 · 4×": ["Enhancing · 4×", "高画質化中 · 4×", "화질 향상 중 · 4×", "增強中 · 4×"],
    "已开启，等待视频": ["On · waiting for video", "オン · 映像待ち", "켜짐 · 영상 대기", "已開啟，等候影片"],
    "单流播放 · RTX VSR 2×": ["Single stream · RTX VSR 2×", "単一ストリーム · RTX VSR 2×", "단일 스트림 · RTX VSR 2×", "單流播放 · RTX VSR 2×"],
    "单流播放 · DLSS 5 NR": ["Single stream · DLSS 5 NR", "単一ストリーム · DLSS 5 NR", "단일 스트림 · DLSS 5 NR", "單流播放 · DLSS 5 NR"],
    "单流播放 · 原片": ["Single stream · Original video", "単一ストリーム · 元の映像", "단일 스트림 · 원본 재생", "單流播放 · 原片"],
    "单流播放 · 等待视频": ["Single stream · Waiting for video", "単一ストリーム · 映像待ち", "단일 스트림 · 영상 대기 중", "單流播放 · 等候影片"],
    "增强处理中": ["Enhancement in progress", "高画質化中", "화질 향상 처리 중", "正在增強畫質"],
    "增强队列已满": ["Enhancement queue full", "高画質化の待ち行列が満杯です", "화질 향상 대기열이 가득 찼습니다", "增強佇列已滿"],
    "增强任务超时": ["Enhancement timed out", "高画質化がタイムアウトしました", "화질 향상 시간 초과", "增強逾時"],
    "增强设置已更改": ["Enhancement settings changed", "高画質化の設定が変更されました", "화질 향상 설정이 변경되었습니다", "增強設定已更改"],
    "增强失败": ["Enhancement failed", "高画質化に失敗しました", "화질 향상 실패", "增強失敗"],
    "增强文件未就绪": ["Enhanced file unavailable", "高画質版を利用できません", "향상된 파일을 사용할 수 없습니다", "增強檔案未就緒"],
    "增强版已就绪，可用于下次播放": ["Enhanced copy ready for the next playback.", "高画質版の準備完了。次の再生で利用できます。", "향상된 영상이 준비됐습니다. 다음 재생부터 사용할 수 있습니다.", "增強版已就緒，下次播放就可以用"],
    "RTX VSR 2× 已就绪，可用于下次播放": ["RTX VSR 2× ready for the next playback.", "RTX VSR 2× の準備完了。次の再生で利用できます。", "RTX VSR 2× 준비 완료. 다음 재생부터 사용할 수 있습니다.", "RTX VSR 2× 已就緒，本段繼續播放原片"],
    "会话或片段已更新": ["Session or clip changed", "セッションまたは映像が変わりました", "세션 또는 구간이 변경되었습니다", "通話或片段已更新"],
    "页面尚未连接到会话": ["Page not connected to the session", "ページがセッションに接続されていません", "페이지가 세션에 연결되지 않았습니다", "頁面尚未連接到通話"],
    "片段格式不支持增强": ["Unsupported clip format", "高画質化に対応していない映像形式です", "화질 향상을 지원하지 않는 형식입니다", "片段格式不支援增強"],
    "渲染中断，等待下一段完成后恢复增强": ["Render interrupted; enhancement resumes after the next completed render", "レンダリング中断。次のレンダリング完了後に高画質化を再開", "렌더링 중단. 다음 렌더링 완료 후 향상 재개", "渲染中斷，等下一段完成後恢復增強"],
    "单流播放增强 · DLSS 5 NR（实验性串行）": ["Single-stream playback enhancement · DLSS 5 NR (experimental serial)", "単一ストリーム再生の高画質化 · DLSS 5 NR（実験的・直列）", "단일 스트림 재생 화질 향상 · DLSS 5 NR (실험적 직렬)", "單流播放增強 · DLSS 5 NR（實驗性串行）"],
    "未能确认单流设置，请重试": ["Single-stream settings unconfirmed. Please retry.", "単一ストリームの設定を確認できません。もう一度お試しください。", "단일 스트림 설정을 확인할 수 없습니다. 다시 시도하세요.", "未能確認單流設定，請再試。"],
    "适用于实时播放和回放。默认自然（强度 / 局部色调 / 局部结构为 1.0 / 1.0 / 0.0）。调低通常更快、更省资源。调高、选 4×、保留原色或切换 VSR 可能增加 GPU 耗时或显存占用。Tela 与增强互斥。实验性串行模式较慢，每段增强完成后才播放。失败时等待并重试，可关闭总开关播放原片。": [
      "Applies to live playback and replay. Natural defaults to 1.0 / 1.0 / 0.0 for strength, local tone and local structure. Lower values usually run faster. Higher values, 4×, preserving tone or switching VSR may use more GPU time or VRAM. Tela and enhancement run exclusively. Experimental serial mode is slower: every clip waits for enhancement before playback. Failures pause and retry; turn off enhancement to play originals.",
      "ライブ再生とリプレイに適用します。初期設定はナチュラル（強度 / 局所トーン / 局所構造は 1.0 / 1.0 / 0.0）。低い値ほど通常は高速です。値を上げる、4× を選ぶ、元の色調を保持する、VSR を切り替えると、GPU 時間や VRAM 使用量が増える場合があります。Tela と高画質化を直列処理します（実験的）。低速ですが、各クリップは高画質化が完了するまで待機します。失敗時は再試行します。",
      "실시간 재생과 다시 보기에 적용됩니다. 기본값은 자연스럽게(강도 / 부분 색조 / 부분 구조 1.0 / 1.0 / 0.0)입니다. 낮추면 보통 더 빠릅니다. 값을 높이거나 4×, 원래 색조 유지, VSR 전환을 선택하면 GPU 시간이나 VRAM 사용량이 늘 수 있습니다. Tela와 향상은 실험적 직렬 처리입니다. 느리지만 각 클립은 향상이 완료될 때까지 기다립니다. 실패하면 재시도합니다.",
      "適用於即時播放同重播。預設自然（強度 / 局部色調 / 局部結構為 1.0 / 1.0 / 0.0）。調低通常較快、較慳資源。調高、揀 4×、保留原色或切換 VSR 可能增加 GPU 耗時或顯存用量。Tela 同增強互斥。實驗性串行模式較慢，每段增強完成先播放。失敗時等待並重試，可關閉總開關播放原片。"
    ],
    "增强启动中，播放原片": ["Starting · original video", "起動中 · 元の映像", "시작 중 · 원본 재생", "啟動中，播放原片"],
    "正在增强 · 2×": ["Enhancing · 2×", "高画質化中 · 2×", "화질 향상 중 · 2×", "增強中 · 2×"],
    "不可用，播放原片": ["Unavailable · original video", "利用不可 · 元の映像", "사용 불가 · 원본 재생", "未能使用，播放原片"],
    "工具或运行库缺失或不匹配": ["Tool or runtime missing or incompatible", "ツールまたはランタイムが未設定・非対応", "도구 또는 런타임 누락 또는 호환 불가", "工具或執行庫缺失或不符"],
    "需 384×672 以内的低分辨率原片": ["Requires low-res input up to 384×672", "384×672 以下の低解像度映像が必要", "384×672 이하 저해상도 영상 필요", "需要 384×672 或以下嘅原片"],
    "显存不足": ["Insufficient VRAM", "VRAM 不足", "VRAM 부족", "顯存不足"],
    "GPU 不支持或检测失败": ["Unsupported GPU or detection failed", "GPU 非対応・検出失敗", "GPU 미지원 또는 감지 실패", "GPU 不支援或偵測失敗"],
    "增强器忙": ["Enhancer busy", "処理中", "향상 기능 사용 중", "增強器忙碌"],
    "增强未赶上播放": ["Enhancement late", "処理が再生に追いつきません", "처리 지연", "增強趕唔切播放"],
    "增强进程或连接异常": ["Worker or connection failed", "処理または接続エラー", "처리 또는 연결 오류", "增強程序或連線異常"],
    "片段已更新或不支持": ["Clip changed or unsupported", "映像が変更されたか非対応です", "영상 변경 또는 미지원", "片段已更新或不支援"],
    "底模": ["Base model", "ベースモデル", "기본 모델"],
    "刷新底模列表": ["Refresh base model list", "ベースモデル一覧を更新", "기본 모델 목록 새로고침", "重新整理底模清單"],
    "单图临时角色": ["Single-photo character", "写真1枚で一時キャラクターを作成", "사진 한 장으로 임시 캐릭터 만들기"],
    "临时角色": ["Temporary character", "一時キャラクター", "임시 캐릭터"],
    "上传照片创建临时角色": ["Upload photo", "写真をアップロード", "사진 업로드"],
    "更换照片": ["Replace photo", "写真を変更", "사진 교체"],
    "只保留一位临时角色。再次上传会替换原照片，并切换到定制角色库（Ref Mode）。": ["Only one temporary character is saved. Uploading replaces its photo and switches to the custom library (Ref Mode).", "保存できるのは1人だけです。アップロードすると写真を置き換え、カスタムライブラリ（Ref Mode）に切り替えます。", "임시 캐릭터는 한 명만 저장됩니다. 업로드하면 기존 사진을 교체하고 커스텀 라이브러리(Ref Mode)로 전환합니다."],
    "选择此角色": ["Select character", "このキャラクターを選択", "이 캐릭터 선택"],
    "当前角色": ["Current character", "選択中", "현재 캐릭터"],
    "正在上传照片…": ["Uploading photo…", "写真をアップロード中…", "사진 업로드 중…"],
    "照片已保存，正在切换到定制角色库…": ["Photo saved. Switching to Ref Mode…", "写真を保存しました。Ref Mode に切り替え中…", "사진을 저장했습니다. Ref Mode로 전환 중…"],
    "正在选择临时角色…": ["Selecting temporary character…", "一時キャラクターを選択中…", "임시 캐릭터 선택 중…"],
    "已选择临时角色": ["Temporary character selected", "一時キャラクターを選択しました", "임시 캐릭터를 선택했습니다"],
    "请选择一张 JPG、PNG 或 WebP 静态图片，长宽均不超过 4096 像素。": ["Choose one still JPG, PNG or WebP image up to 4096 px per side.", "縦横4096ピクセル以内の JPG、PNG、WebP の静止画を1枚選択してください。", "가로와 세로가 각각 4096픽셀 이하인 JPG, PNG 또는 WebP 정지 이미지 한 장을 선택하세요."],
    "照片不能超过 10 MB。": ["The photo must be 10 MB or smaller.", "写真は10 MB以下にしてください。", "사진은 10 MB 이하여야 합니다."],
    "照片上传失败，请重试。": ["Photo upload failed. Try again.", "アップロードできませんでした。もう一度お試しください。", "사진을 업로드하지 못했습니다. 다시 시도하세요."],
    "角色库正在切换，请稍后重试。": ["The library is switching. Try again shortly.", "ライブラリの切り替え後にお試しください。", "라이브러리 전환 후 다시 시도하세요."],
    "照片已保存，Ref Mode 尚未就绪。请重试切换。": ["Photo saved. Ref Mode is not ready. Retry the switch.", "写真を保存しました。Ref Mode の準備ができていません。切り替えを再試行してください。", "사진을 저장했습니다. Ref Mode가 준비되지 않았습니다. 전환을 다시 시도하세요."],
    "照片或通话已更换，请重新选择临时角色。": ["The photo or call changed. Select the temporary character again.", "写真か通話が変わりました。一時キャラクターを再選択してください。", "사진이나 통화가 변경되었습니다. 임시 캐릭터를 다시 선택하세요."],
    "暂时无法选择临时角色，请重试。": ["Could not select the temporary character. Try again.", "一時キャラクターを選択できませんでした。もう一度お試しください。", "임시 캐릭터를 선택할 수 없습니다. 다시 시도하세요."],
    "提示词版本": ["Prompt version", "プロンプトのバージョン", "프롬프트 버전"],
    "v1（原版）": ["v1 (Original)", "v1（オリジナル）", "v1 (기본)"],
    "v2（H3 结构化）": ["v2 (H3 structured)", "v2（H3 構造化）", "v2 (H3 구조화)"],
    "显示性能数据（调试）": ["Show performance data (debug)", "性能データを表示（デバッグ）", "성능 데이터 표시 (디버그)"],
    "ComfyUI 路径": ["ComfyUI path", "ComfyUI パス", "ComfyUI 경로"],
    "本机安装": ["Local installs", "ローカル一覧", "로컬 설치"],
    "+ 添加 LoRA": ["+ Add LoRA", "+ LoRA を追加", "+ LoRA 추가"],
    "扫描目录": ["Scanned folders", "検索先", "검색 폴더"],
    "文件": ["File", "ファイル", "파일"],
    "模式": ["Mode", "モード", "모드"],
    "应用并重启": ["Apply & restart", "適用して再起動", "적용 및 재시작"],
    "普通话": ["Mandarin", "標準中国語", "표준 중국어"],
    "四川话": ["Sichuanese", "四川語", "쓰촨 방언"],
    "家": ["H3", "H3", "H3"],
    "H3 角色通话": ["H3 Live Chat", "H3 キャラクター通話", "H3 캐릭터 통화"],
    "见个面，慢慢聊。": ["Let’s talk.", "ゆっくり話そう。", "편하게 이야기해요."],
    "未加入": ["Offline", "未接続", "미접속"],
    "浏览器建议": ["Browser advice", "推奨ブラウザ", "권장 브라우저"],
    "当前是": ["You’re using the ", "現在のブラウザは", "현재 "],
    "内置浏览器，通话可能卡顿。建议复制链接，用 Chrome 或 Safari 打开。": [" in-app browser. For smoother calls, open this link in Chrome or Safari.", "のアプリ内ブラウザです。通話が途切れる場合はリンクをコピーして Chrome か Safari で開いてください。", " 앱 내 브라우저입니다. 통화가 끊기면 링크를 복사해 Chrome 또는 Safari에서 열어 주세요."],
    "复制链接": ["Copy link", "リンクをコピー", "링크 복사"],
    "要复制的通话链接": ["Call link", "通話リンク", "통화 링크"],
    "微信": ["WeChat", "WeChat", "위챗"],
    "链接已复制，请粘贴到 Chrome 或 Safari。": ["Link copied. Paste it into Chrome or Safari.", "リンクをコピーしました。Chrome か Safari に貼り付けてください。", "링크를 복사했습니다. Chrome 또는 Safari에 붙여 넣으세요."],
    "请长按选中的链接，手动复制。": ["Press and hold the link to copy it.", "選択したリンクを長押ししてコピーしてください。", "선택한 링크를 길게 눌러 복사하세요."],
    "取消准备": ["Cancel", "キャンセル", "취소"],
    "机器正忙": ["Server busy", "サーバーが混雑しています", "서버 혼잡"],
    "这台机器正忙，请 5 分钟后再试。": ["Please try again in five minutes.", "5 分後にもう一度お試しください。", "5분 후 다시 시도하세요."],
    "知道了": ["OK", "確認", "확인"],
    "加入通话": ["Join call", "通話に参加", "통화 참여"],
    "可直接在下方输入文字；麦克风需单独启用。": ["Type below or enable your microphone.", "下に入力するか、マイクを有効にしてください。", "아래에 입력하거나 마이크를 켜세요."],
    "通话网络质量": ["Network quality", "通話の通信品質", "통화 네트워크 품질"],
    "网络正在测": ["Checking network", "通信を確認中", "네트워크 확인 중"],
    "丢包": ["Loss", "パケット損失", "패킷 손실"],
    "详情": ["Details", "詳細", "상세"],
    "下行画面和声音丢包率中较高的一项": ["Higher of audio and video packet loss", "映像と音声の受信パケット損失率の高い方", "수신 영상과 음성 중 높은 패킷 손실률"],
    "下行丢包（画面 / 声音）": ["Downlink loss (video / audio)", "受信損失（映像 / 音声）", "수신 손실 (영상 / 음성)"],
    "上行声音丢包": ["Audio uplink loss", "送信音声の損失", "송신 음성 손실"],
    "下行抖动": ["Downlink jitter", "受信ジッター", "수신 지터"],
    "收到的画面": ["Received video", "受信映像", "수신 영상"],
    "画面可能会糊，建议换 Wi‑Fi 或换个位置。": ["For clearer video try Wi-Fi or a different location.", "映像が乱れる場合は Wi-Fi や場所を変えてみてください。", "화면이 흐리면 Wi-Fi나 위치를 변경해 보세요."],
    "实时角色画面": ["Live video", "ライブ映像", "실시간 영상"],
    "可以开始说话了": ["You can speak now", "話しかけてください", "말씀하세요"],
    "正在连接…": ["Connecting…", "接続中…", "연결 중…"],
    "输入对话": ["Message", "メッセージ", "메시지"],
    "说句话，或输入招招手、换个衣服": ["Say hello, or try “wave”", "挨拶や「手を振って」などを入力", "인사하거나 ‘손 흔들어’라고 입력하세요"],
    "发送": ["Send", "送信", "보내기"],
    "通话文字": ["Transcript", "会話履歴", "대화 기록"],
    "最近两轮 · 最新在上": ["Last two turns · newest first", "直近 2 件・新しい順", "최근 대화 2개 · 최신순"],
    "说话后，识别和回复会显示在这里。": ["Your messages and replies will appear here.", "発言と返答がここに表示されます。", "내가 한 말과 답변이 여기에 표시됩니다."],
    "识别": ["You", "あなた", "나"],
    "回复": ["Reply", "返答", "답변"],
    "麦克风未接入": ["Mic off", "マイク未接続", "마이크 꺼짐"],
    "停止朗读": ["Stop", "再生停止", "재생 중지"],
    "挂断": ["Hang up", "通話終了", "통화 종료"],
    "对白输出": ["Audio output", "音声出力", "오디오 출력"],
    "回复时使用媒体播放": ["Use media playback for replies", "応答時にメディア再生を使う", "답변 시 미디어 재생 사용"],
    "回复时关麦，播完自动恢复，浏览器可能再次请求授权。": ["The mic turns off during replies. Your browser may ask for permission again.", "返答中はマイクを切り、再生後に自動で戻します。再度許可を求められることがあります。", "답변 중 마이크가 꺼지고 재생 후 다시 켜집니다. 권한을 다시 요청할 수 있습니다."],
    "搜索结果链接": ["Search results", "検索結果のリンク", "검색 결과 링크"],
    "网络路径：正在检测…": ["Checking network…", "通信経路を確認中…", "네트워크 경로 확인 중…"],
    "即时提示词": ["Live prompt", "リアルタイム指示", "실시간 프롬프트"],
    "应用到下一段": ["Apply to next clip", "次の区間に適用", "다음 구간에 적용"],
    "提示词修改前后": ["Prompt changes", "指示の変更前後", "프롬프트 변경 전후"],
    "默认人设": ["Default persona", "初期設定", "기본 캐릭터 설정"],
    "录制画面": ["Record", "録画", "녹화"],
    "生成选项（自动保存，下一段生效）": ["Generation settings · autosaved for the next clip", "生成設定（自動保存・次の区間から有効）", "생성 설정 (자동 저장 · 다음 구간부터 적용)"],
    "默认": ["Default", "既定", "기본값"],
    "关闭": ["Off", "オフ", "꺼짐", "關閉"],
    "Bicubic（基线）": ["Bicubic (baseline)", "Bicubic（基準）", "Bicubic (기준)"],
    "RTX VSR 低": ["RTX VSR Low", "RTX VSR 低", "RTX VSR 낮음"],
    "RTX VSR 中": ["RTX VSR Medium", "RTX VSR 中", "RTX VSR 중간"],
    "RTX VSR 高": ["RTX VSR High", "RTX VSR 高", "RTX VSR 높음"],
    "RTX VSR 极高": ["RTX VSR Ultra", "RTX VSR 最高", "RTX VSR 최고"],
    "RTX VSR 高码率 · 低": ["RTX VSR High bitrate · Low", "RTX VSR 高ビットレート · 低", "RTX VSR 고비트레이트 · 낮음"],
    "RTX VSR 高码率 · 中": ["RTX VSR High bitrate · Medium", "RTX VSR 高ビットレート · 中", "RTX VSR 고비트레이트 · 중간"],
    "RTX VSR 高码率 · 高": ["RTX VSR High bitrate · High", "RTX VSR 高ビットレート · 高", "RTX VSR 고비트레이트 · 높음"],
    "RTX VSR 高码率 · 极高": ["RTX VSR High bitrate · Ultra", "RTX VSR 高ビットレート · 最高", "RTX VSR 고비트레이트 · 최고"],
    "DLSS（每帧重置）": ["DLSS (reset every frame)", "DLSS（毎フレームリセット）", "DLSS (매 프레임 초기화)"],
    "DLSS（段内保留历史）": ["DLSS (keep segment history)", "DLSS（区間内の履歴を保持）", "DLSS (구간 내 기록 유지)"],
    "下一段对白生效。超分失败或超过 15 秒时播放原片。": ["Applies to the next speech segment. The original plays if upscaling fails or takes over 15 seconds.", "次の発話から適用。失敗時や15秒を超えた場合は元の映像を再生します。", "다음 대사부터 적용됩니다. 실패하거나 15초를 넘기면 원본을 재생합니다."],
    "实验：2× RTX 超分（可能变慢，仅试用）": ["Experimental 2× RTX upscaling (may be slower, trial only)", "実験：2× RTX 超解像（試用版・速度低下の可能性あり）", "실험용 2× RTX 초해상도 (느려질 수 있음, 체험용)"],
    "长回复先攒几段再开播": ["Buffer long replies before playback", "長い返答を先にバッファする", "긴 답변을 미리 버퍼링"],
    "长歌播放更连贯，但开播会更晚。下次回复生效。": ["Long songs play more smoothly but start later. Applies to the next reply.", "長い歌が途切れにくくなりますが、再生開始が遅くなります。次の返答から有効です。", "긴 노래가 덜 끊기지만 재생이 늦게 시작됩니다. 다음 답변부터 적용됩니다."],
    "对话刷新（Dialog Refresh）": ["Dialog Refresh", "対話のリフレッシュ", "대화 새로고침"],
    "按时长刷新": ["Refresh by elapsed time", "経過時間で更新", "경과 시간에 따라 새로고침"],
    "每轮刷新": ["Refresh every turn", "毎ターン更新", "매 턴 새로고침"],
    "刷新间隔（秒）": ["Refresh interval (seconds)", "更新間隔（秒）", "새로고침 간격(초)"],
    "仅对话模式。默认按时长刷新，30–300 秒，默认 180 秒。下一轮开始时生效，不打断播放。静默期间不会自动刷新。": ["Dialogue only. Timed by default, 30–300 seconds (default 180). Applies at the next turn without interrupting playback. No automatic refresh during silence.", "対話モードのみ。標準は時間指定で、30～300 秒（初期値 180 秒）。再生を中断せず、次のターンから有効です。無言の間は自動更新されません。", "대화 모드 전용입니다. 기본은 시간 기준이며 30~300초(기본 180초)입니다. 재생 중단 없이 다음 턴부터 적용됩니다. 대화가 없을 때는 자동으로 새로고침하지 않습니다."],
    "世界过场时长（秒）": ["World cutscene duration (seconds)", "ワールド導入シーンの長さ（秒）", "세계 진입 장면 길이(초)"],
    "5–60 秒，默认 30 秒。下次从通话进入游戏或电影时生效。": ["5–60 seconds, default 30. Applies next time you enter a game or movie from a call.", "5～60 秒、初期値は 30 秒。次に通話からゲームや映画に入るときに適用されます。", "5~60초, 기본값 30초. 다음에 통화에서 게임이나 영화로 진입할 때 적용됩니다."],
    "负向提示词": ["Negative prompt", "ネガティブプロンプト", "네거티브 프롬프트"],
    "CFG 大于 1 时才使用负向提示词。": ["The negative prompt applies when CFG is above 1.", "ネガティブプロンプトは CFG が 1 を超えると適用されます。", "CFG가 1보다 클 때만 네거티브 프롬프트가 적용됩니다."],
    "编码质量 CRF": ["Encoding quality · CRF", "エンコード品質 CRF", "인코딩 품질 CRF"],
    "CRF 为 0–51 的整数，默认 27。数值越低，画质越高，文件通常越大。": ["CRF ranges from 0 to 51. The default is 27. Lower values improve quality and usually increase file size.", "CRF は 0～51 の整数です。既定値は 27 です。低いほど高画質になり、通常はファイルが大きくなります。", "CRF는 0~51의 정수이며 기본값은 27입니다. 낮을수록 화질이 높아지고 보통 파일 크기도 커집니다."],
    "恢复生成默认值": ["Reset generation settings", "生成設定をリセット", "생성 설정 초기화"],
    "重锚方案（实验）": ["Reanchor scheme (experimental)"],
    "现状 · 8 段 · 0.90 · 开场根锚": ["Default · 8 clips · 0.90 · opening"],
    "频繁 · 4 段 · 0.80 · 开场根锚": ["Frequent · 4 clips · 0.80 · opening"],
    "两格历史 · 开场 2 格 + 最近 5 格": ["Two-slot history · first 2 + latest 5"],
    "原始历史 · 最近 7 格": ["Original history · latest 7"],
    "按分辨率恢复": ["Use resolution default"],
    "读取设置中…": ["Loading settings…"],
    "仅本次通话。两格历史从同一镜头第 3 段开始用于待机和对白。周期重锚支持当前分辨率。": ["For this call. Two-slot history starts on clip 3 of each shot for idle and speech. Periodic refresh supports the current resolution."],
    "近端 · 8 段 · 0.90 · 近端尾": ["Recent · 8 clips · 0.90 · recent tail"],
    "近端 · 8 段 · 0.80 · 近端尾": ["Recent · 8 clips · 0.80 · recent tail"],
    "双锚 · 8 段 · 0.90 · 开场与近端各半": ["Dual · 8 clips · 0.90 · 50/50"],
    "数字表示重锚间隔和混合幅度。现状档在满 4 段后若漂移超限可提前触发，其余档间隔固定。": ["Numbers show the interval and blend strength. Drift can trigger the default after 4 clips. Other intervals are fixed."],
    "近端取本轮第 2–4 段中最近的稳定尾帧，缺失时用开场根锚。双锚各取一半。": ["Recent uses the latest stable tail from clips 2–4 of this cycle, falling back to the opening. Dual uses equal parts of both."],
    "仅本次通话，待机和对白均适用。启用自动重锚时，下次重锚生效。可能影响漂移和动作连贯性。": ["When automatic reanchoring is enabled, changes apply at the next reanchor during idle or speech in this call. May affect drift and motion continuity."],
    "Anchor 漂移控制": ["Anchor drift control", "Anchor のずれ補正", "Anchor 드리프트 보정"],
    "强度": ["Strength", "強度", "강도", "強度"],
    "默认关闭 · 强度 0.25": ["Off by default · strength 0.25", "既定はオフ・強度 0.25", "기본 꺼짐 · 강도 0.25"],
    "恢复关闭": ["Reset to off", "オフに戻す", "꺼짐으로 초기화"],
    "设置会保留到下次通话。首段建立参考，续接时渐入。实验功能可能影响人物比例与动作。": ["Saved for future calls. The first clip sets a reference for subsequent clips. This may affect proportions and movement.", "次回の通話にも適用されます。最初の区間を基準に徐々に反映します。体型や動きに影響する場合があります。", "다음 통화에도 유지됩니다. 첫 구간을 기준으로 서서히 적용합니다. 체형과 동작에 영향을 줄 수 있습니다."],
    "应用": ["Apply", "適用", "적용"],
    "引擎启动参数（改动后需重启）": ["Engine settings · restart required", "エンジン設定（再起動が必要）", "엔진 설정 (재시작 필요)"],
    "视频解码器（VAE）": ["Video decoder (VAE)", "動画デコーダー（VAE）", "비디오 디코더(VAE)"],
    "现用 · 36 层（默认，画质优先）": ["Standard · 36 layers (default, quality)", "標準 · 36 層（既定、画質優先）", "기본 · 36층 (화질 우선)"],
    "FAST8 · 8 层（速度优先）": ["FAST8 · 8 layers (speed)", "FAST8 · 8 層（速度優先）", "FAST8 · 8층 (속도 우선)"],
    "解码器和精度可自由组合，重启引擎后生效。": ["Choose a decoder and precision, then restart the engine to apply.", "デコーダーと精度を選択し、エンジンを再起動すると反映されます。", "디코더와 정밀도를 선택한 후 엔진을 다시 시작하면 적용됩니다."],
    "Sol-24L · 24 层（仅 384×640）": ["Sol-24L · 24 layers (384×640 only)", "Sol-24L · 24 層（384×640 のみ）", "Sol-24L · 24층 (384×640 전용)"],
    "解码精度": ["Decode precision", "デコード精度", "디코딩 정밀도"],
    "默认 spark": ["Default spark", "既定の spark", "기본 spark"],
    "分辨率": ["Resolution", "解像度", "해상도"],
    "自定义": ["Custom", "カスタム", "사용자 지정", "自訂"],
    "宽度 (px)": ["Width (px)", "幅 (px)", "너비 (px)"],
    "高度 (px)": ["Height (px)", "高さ (px)", "높이 (px)"],
    "默认 320 × 512，宽高须为 32 的倍数。提高分辨率可能导致段间停顿。": ["Default 320 × 512. Use multiples of 32. Higher resolutions may cause pauses between clips.", "既定は 320 × 512。32 の倍数を指定してください。高解像度では再生が途切れることがあります。", "기본값 320 × 512. 32의 배수를 입력하세요. 해상도가 높으면 구간 사이에 끊길 수 있습니다."],
    "默认 384 × 512，宽高须为 32 的倍数。提高分辨率可能导致段间停顿。": ["Default 384 × 512. Use multiples of 32. Higher resolutions may cause pauses between clips.", "既定は 384 × 512。32 の倍数を指定してください。高解像度では再生が途切れることがあります。", "기본값 384 × 512. 32의 배수를 입력하세요. 해상도가 높으면 구간 사이에 끊길 수 있습니다."],
    "重启引擎": ["Restart engine", "エンジンを再起動", "엔진 재시작"],
    "重置为默认": ["Restore defaults", "既定値に戻す", "기본값 복원"],
    "导演提示词（最近一段）": ["Director prompt · latest clip", "演出指示（直近の区間）", "연출 프롬프트 (최근 구간)"],
    "段号": ["Clip", "区間", "구간"],
    "· 尺寸": ["· Size", "· サイズ", "· 크기"],
    "· 步数": ["· Steps", "· ステップ数", "· 단계 수"],
    "· 采样器": ["· Sampler", "· サンプラー", "· 샘플러"],
    "状态快照": ["State snapshot", "状態のスナップショット", "상태 스냅샷"],
    "刷新": ["Refresh", "更新", "새로고침"],
    "对白语言": ["Spoken language", "会話の言語", "대화 언어"],
    "正在读取…": ["Loading…", "読み込み中…", "불러오는 중…"],
    "读取失败，请重新展开面板": ["Could not load. Reopen the panel.", "読み込み失敗。パネルを開き直してください", "패널을 다시 열어 주세요"],
    "先进入通话": ["Join a call first.", "先に通話に参加してください", "먼저 통화에 참여하세요"],
    "请等待读取会话状态": ["Loading call settings…", "通話設定の読み込み中です", "통화 설정을 불러오는 중입니다"],
    "强度请填写 0 到 1 之间的数值": ["Enter a strength from 0 to 1.", "強度は 0 から 1 で指定してください", "강도는 0에서 1 사이로 입력하세요"],
    "正在应用…": ["Applying…", "適用中…", "적용 중…"],
    "已应用": ["Applied", "適用済み", "적용됨"],
    "Anchor 已恢复默认关闭": ["Anchor reset to off", "Anchor をオフに戻しました", "Anchor를 끔으로 초기화했습니다"],
    "未运行": ["Stopped", "停止中", "중지됨"],
    "已修改，需要重启才生效": ["Restart to apply changes.", "再起動後に反映されます", "재시작 후 적용됩니다"],
    "重启中…（约 40 秒）": ["Restarting (about 40 seconds)…", "再起動中（約 40 秒）…", "재시작 중 (약 40초)…"],
    "重启失败，看日志": ["Restart failed. Check the log.", "再起動に失敗しました。ログを確認してください", "재시작 실패. 로그를 확인하세요"],
    "正在重启引擎并加载模型，请稍候…": ["Restarting the engine and loading the model. Please wait…", "エンジンを再起動してモデルを読み込んでいます。お待ちください…", "엔진을 재시작하고 모델을 불러오는 중입니다. 잠시만 기다려 주세요…"],
    "正在加载模型，请稍候…": ["Loading the model. Please wait…", "モデルを読み込んでいます。お待ちください…", "모델을 불러오는 중입니다. 잠시만 기다려 주세요…"],
    "已等待 {n} 秒": ["Waited {n} s", "{n} 秒経過", "{n}초 경과"],
    "预计约 {n} 秒": ["Estimated time ~{n} s", "所要時間は約 {n} 秒", "예상 시간 약 {n}초"],
    "引擎已就绪": ["Engine ready", "エンジンの準備ができました", "엔진 준비 완료"],
    "引擎重启失败，请查看日志": ["Engine restart failed. Check the logs.", "エンジンの再起動に失敗しました。ログを確認してください", "엔진 재시작에 실패했습니다. 로그를 확인하세요"],
    "正在重置并重启…": ["Resetting and restarting…", "リセットして再起動中…", "초기화 후 재시작 중…"],
    "已重置为默认并重启": ["Defaults restored and engine restarted.", "設定を戻して再起動しました", "기본값 복원 및 재시작 완료"],
    "(还没有生成)": ["(No clips yet)", "（未生成）", "(아직 생성되지 않음)"],
    "对方正在听": ["Listening", "聞いています", "듣는 중"],
    "正在识别…": ["Transcribing…", "音声認識中…", "음성 인식 중…"],
    "对方正在想": ["Thinking", "考えています", "생각 중"],
    "正在准备回应…": ["Buffering…", "返答を準備中…", "답변 준비 중…"],
    "对方正在说": ["Speaking", "話しています", "말하는 중"],
    "本轮未完成，可以继续说话": ["Please try speaking again.", "もう一度話しかけてください", "다시 말씀해 주세요"],
    "正在调整镜头": ["Moving camera", "カメラ調整中", "카메라 조정 중"],
    "正在准备画面": ["Preparing scene", "映像を準備中", "화면 준비 중"],
    "正在准备动作": ["Preparing action", "動作を準備中", "동작 준비 중"],
    "正在准备回答": ["Preparing reply", "返答を準備中", "답변 준비 중"],
    "网速较慢，正在缓冲…": ["Slow connection. Buffering…", "通信が遅いためバッファリング中…", "네트워크가 느려 버퍼링 중…"],
    "缓冲较慢，正在继续加载。": ["Slow connection. Still loading.", "バッファリング中です。しばらくお待ちください。", "버퍼링 중입니다. 잠시만 기다리세요."],
    "已挂断": ["Call ended", "通話終了", "통화 종료"],
    "正在自动重连": ["Reconnecting", "再接続中", "재연결 중"],
    "正在接入麦克风": ["Connecting mic", "マイク接続中", "마이크 연결 중"],
    "已加入": ["Connected", "接続済み", "연결됨"],
    "文字可用 · 麦克风重连中": ["Chat available · reconnecting mic", "文字入力可・マイク再接続中", "채팅 가능 · 마이크 재연결 중"],
    "文字对话": ["Text chat", "テキスト通話", "텍스트 채팅"],
    "正在接入…": ["Joining…", "参加中…", "참여 중…"],
    "已加入通话": ["In call", "通話中", "통화 중"],
    "麦克风重连中": ["Reconnecting mic", "マイク再接続中", "마이크 재연결 중"],
    "会话已恢复": ["Call restored", "通話を復元しました", "통화 복원됨"],
    "麦克风已关": ["Muted", "ミュート中", "음소거"],
    "正在开麦": ["Starting mic", "マイク起動中", "마이크 켜는 중"],
    "麦克风已开": ["Mic on", "マイクオン", "마이크 켜짐"],
    "麦克风暂停": ["Mic paused", "マイク一時停止", "마이크 일시 정지"],
    "系统默认": ["System default", "システム既定", "시스템 기본값"],
    "已选设备暂不可用": ["Device unavailable", "デバイスが利用できません", "선택한 기기 사용 불가"],
    "无法切换输出，请检查系统音频设置。": ["Check your system audio settings.", "出力を変更できません。音声設定を確認してください。", "출력을 전환할 수 없습니다. 시스템 사운드 설정을 확인하세요."],
    "加入通话后可使用麦克风，也可直接在下方输入文字。": ["Join to use your mic, or type below.", "通話に参加してマイクを使うか、下に入力してください。", "통화에 참여해 마이크를 사용하거나 아래에 입력하세요."],
    "麦克风已接入，也可继续使用文字对话。": ["Mic connected. You can also type.", "マイク接続済み。文字でも会話できます。", "마이크 연결됨. 채팅도 가능합니다."],
    "通话已结束": ["Call ended", "通話が終了しました", "통화가 종료되었습니다"],
    "重新加入通话或发送文字即可继续。": ["Rejoin or send a message to continue.", "再参加するか、メッセージを送ってください。", "다시 참여하거나 메시지를 보내세요."],
    "已应用到下一段": ["Applied to next clip", "次の区間に適用しました", "다음 구간에 적용됨"],
    "停止并保存录制": ["Stop and save", "停止して保存", "중지 및 저장"],
    "麦克风权限被拒绝，请在浏览器及系统设置中允许麦克风。": ["Allow microphone access in your browser and system settings.", "ブラウザと端末の設定でマイクを許可してください。", "브라우저와 시스템 설정에서 마이크를 허용하세요."],
    "未找到麦克风，请连接录音设备。": ["Connect a microphone to continue.", "マイクを接続してください。", "마이크를 연결하세요."],
    "麦克风被占用或系统无法读取，请检查设备。": ["Mic busy or unavailable. Check your device.", "マイクを使用できません。端末を確認してください。", "마이크를 사용할 수 없습니다. 기기를 확인하세요."],
    "录音设备不支持请求参数，请更换设备。": ["Unsupported mic settings. Try another device.", "別の録音デバイスをお試しください。", "다른 녹음 기기를 사용하세요."],
    "麦克风接入失败，请检查权限和设备；文字对话仍可使用。": ["Check mic permissions and hardware. You can still type.", "マイクの権限と接続を確認してください。文字でも会話できます。", "마이크 권한과 기기를 확인하세요. 채팅도 가능합니다."],
    "麦克风已断开，请重新加入通话。": ["Mic disconnected. Rejoin the call.", "マイクが切断されました。通話に再参加してください。", "마이크 연결이 끊겼습니다. 통화에 다시 참여하세요."],
    "麦克风已断开，文字通话仍可继续；连接设备后点击加入通话。": ["Mic disconnected. Reconnect it and join again, or type.", "マイクを接続して再参加するか、文字で会話してください。", "마이크를 연결해 다시 참여하거나 채팅하세요."],
    "麦克风未能恢复，请点“加入通话”重试。文字对话仍可用。": ["Click Join call to retry the mic, or type.", "マイクを再開できません。「通話に参加」を押すか文字で会話してください。", "마이크 복구 실패. 통화 참여를 누르거나 채팅하세요."],
    "当前浏览器不支持麦克风音频处理，请使用文字对话。": ["This browser cannot process mic audio. Please type.", "音声処理に対応していません。文字で会話してください。", "음성 처리를 지원하지 않습니다. 채팅을 이용하세요."],
    "麦克风未启用，请先使用文字对话。": ["Mic disabled. Please type.", "マイクが無効です。文字で会話してください。", "마이크가 꺼져 있습니다. 채팅을 이용하세요."],
    "当前连接无法访问麦克风，请使用安全连接；文字对话仍可使用。": ["Use a secure connection to access your mic, or type.", "安全な接続に切り替えるか、文字で会話してください。", "보안 연결로 전환하거나 채팅을 이용하세요."],
    "当前浏览器不支持语音采集模块，请使用文字对话。": ["Mic input unavailable in this browser. Please type.", "音声入力に対応していません。文字で会話してください。", "음성 입력을 지원하지 않습니다. 채팅을 이용하세요."],
    "麦克风连接未完成，正在自动重连；文字对话仍可使用。": ["Reconnecting mic. You can still type.", "マイク再接続中です。文字でも会話できます。", "마이크 재연결 중입니다. 채팅도 가능합니다."],
    "本轮回复或导演指令未能生成，请再说一次。": ["Could not generate a reply. Please try again.", "返答を生成できません。もう一度話してください。", "답변을 생성할 수 없습니다. 다시 말씀해 주세요."],
    "语音识别暂时未完成，请再说一次；也可输入文字。": ["Please speak again or type your message.", "認識できませんでした。もう一度話すか入力してください。", "인식하지 못했습니다. 다시 말씀하거나 입력하세요."],
    "语音指令未完成，请重试。": ["Couldn’t complete that command. Please try again.", "音声指示を実行できませんでした。もう一度お試しください。", "음성 명령을 실행하지 못했습니다. 다시 시도해 주세요."],
    "连接暂时中断，正在自动恢复；文字已保留。": ["Reconnecting. Your text is saved.", "再接続しています。会話は保持されます。", "재연결 중입니다. 대화 내용은 유지됩니다."],
    "请求未能完成，请检查输入。": ["Check your message and try again.", "入力を確認してください。", "입력을 확인하세요."],
    "会话需要恢复。": ["Restoring call.", "通話を復元しています。", "통화를 복원 중입니다."],
    "会话状态已变化，请再试一次。": ["The call changed. Please try again.", "通話状態が変わりました。再試行してください。", "통화 상태가 바뀌었습니다. 다시 시도하세요."],
    "输入格式不正确，请检查后再试。": ["Check the input format.", "入力形式を確認してください。", "입력 형식을 확인하세요."],
    "当前通话较多，正在等待服务恢复。": ["Server busy. Waiting to reconnect.", "混雑しています。再接続を待っています。", "서버가 혼잡합니다. 재연결을 기다리고 있습니다."],
    "服务暂时无法连接，正在自动恢复。": ["Service unavailable. Reconnecting.", "サーバーに再接続しています。", "서버에 재연결 중입니다."],
    "访客仅可选择公开预设角色。": ["Guests can only choose public presets.", "ゲストは公開キャストのみ選択できます。", "게스트는 공개 배역만 선택할 수 있습니다."],
    "访客无法使用此功能。": ["This feature is unavailable to guests.", "ゲストはこの機能を利用できません。", "게스트는 이 기능을 사용할 수 없습니다."],
    "本轮暂时未完成，可以继续输入文字或稍后再试。": ["Please try again or send a text message.", "もう一度お試しいただくか、文字で会話してください。", "다시 시도하거나 텍스트로 입력하세요."],
    "保存 Snapshot": ["Save snapshot", "スナップショットを保存", "스냅샷 저장"],
    "拷贝 Snapshot": ["Copy snapshot", "スナップショットをコピー", "스냅샷 복사"],
    "加载 Snapshot": ["Load snapshot", "スナップショットを読み込む", "스냅샷 불러오기"],
    "常用设置": ["Common settings", "よく使う設定", "자주 쓰는 설정"],
    "视频压缩编码": ["Video compression", "映像圧縮エンコード", "비디오 압축 인코딩"],
    "快速省流（默认）": ["Fast / low-data (default)", "高速・省データ（既定）", "고속·저용량 (기본값)"],
    "高质量（1M 带宽）": ["High quality (1 Mbps link)", "高画質（1 Mbps 回線）", "고화질 (1 Mbps 회선)"],
    "快速省流：480k 上限、veryfast；高质量：850k 上限、x264 medium，适配网站 1M 带宽，较慢但马赛克更少。下一段生效。": ["Fast: 480k cap, veryfast; High quality: 850k cap, x264 medium, suited to a 1 Mbps site link—slower but less blocky. Applies from the next segment.", "高速・省データ：上限 480k、veryfast。高画質：上限 850k、x264 medium。1 Mbps の回線向けで、低速だがブロックノイズが少ない。次のセグメントから反映。", "고속·저용량: 480k 상한, veryfast; 고화질: 850k 상한, x264 medium, 1 Mbps 회선에 적합하며 느리지만 블록 노이즈가 적음. 다음 세그먼트부터 적용."],
    "应用并重启引擎": ["Apply and restart engine", "適用してエンジンを再起動", "적용 및 엔진 재시작"],
    "渲染设置预设": ["Render settings presets", "レンダリング設定プリセット", "렌더링 설정 프리셋"],
    "AI 说话时释放麦克风（iOS 音量正常，但每轮需权限）": ["Release mic while AI speaks (normal iOS volume, but asks permission each turn)", "AI 発話中はマイクを解放（iOS の音量は正常だが、毎ターン権限が必要）", "AI가 말할 때 마이크 해제 (iOS 볼륨은 정상이지만 매 턴 권한 필요)"],
    "输出音量": ["Output volume", "出力音量", "출력 볼륨"],
    "内部调整发布音频的音量（不动系统音量）；100% 为原始音量，50% 约 -6 dB。下一段对白生效。": ["Adjusts the published audio level internally (system volume unchanged); 100% is original, 50% is about -6 dB. Applies from the next turn.", "配信音声の音量を内部調整（システム音量は変更しません）；100% が元の音量、50% は約 -6 dB。次の発話から反映。", "게시 오디오 볼륨을 내부에서 조정(시스템 볼륨은 변경하지 않음); 100%는 원음, 50%는 약 -6 dB. 다음 턴부터 적용."],
    "Talk Mode 待机照片锚点（实验）": ["Talk Mode idle photo anchor (experimental)", "Talk Mode 待機写真アンカー（実験）", "Talk Mode 대기 사진 앵커 (실험)"],
    "仅对临时单图角色的普通 Talk 待机（Idle）生效（无世界、无动作、无运镜）；不改变语音段，默认关闭。": ["Only for normal Talk idle of temporary single-photo characters (no world, actions, or camera moves); does not change speech segments; off by default.", "一時的な単一写真キャラクターの通常 Talk 待機（Idle）にのみ有効（ワールド・動作・カメラ操作なし）；音声セグメントは変更せず、既定はオフ。", "임시 단일 사진 캐릭터의 일반 Talk 대기(Idle)에만 적용(월드·동작·카메라 이동 없음); 음성 세그먼트는 변경하지 않으며 기본값은 꺼짐."],
    "恢复默认底模": ["Restore default base model", "既定のベースモデルに戻す", "기본 베이스 모델 복원"],
    "对话模式": ["Dialogue mode", "対話モード", "대화 모드"],
    "粤语": ["Cantonese", "広東語", "광둥어"],
    "东北话": ["Dongbei", "中国東北方言", "둥베이 방언"],
    "英式英语": ["British English", "イギリス英語", "영국 영어"],
    "美式英语": ["US English", "アメリカ英語", "미국 영어"],
    "English": ["English", "英語", "영어"],
    "日本語": ["Japanese", "日本語", "일본어"],
    "한국어": ["Korean", "韓国語", "한국어"],
  };
  const bindings = new Map();
  const localeIndex = {zh:0,en:1,ja:2,ko:3};
  let code = 'zh', locale = 'zh';
  function variants(zh, en, ja, ko){
    const row = labels[zh] || [];
    return [zh, en ?? row[0] ?? zh, ja ?? row[1] ?? zh, ko ?? row[2] ?? zh, row[3] ?? zh];
  }
  const translationIndex=()=>locale==='zh' && code==='yue'?4:localeIndex[locale];
  function translate(...args){
    return variants(...args)[translationIndex()];
  }
  function bind(node, values){
    bindings.set(node, values);
    node.textContent = values[translationIndex()];
  }
  function label(node, ...args){
    bind(node, variants(...args));
  }
  function init(){
    const walker = document.createTreeWalker(document.documentElement,NodeFilter.SHOW_TEXT);
    while(walker.nextNode()){
      const node = walker.currentNode, zh = node.data.trim();
      if(Object.hasOwn(labels,zh)) bindings.set(node,variants(zh).map(value=>node.data.replace(zh,value)));
    }
    for(const attr of ['aria-label','placeholder','title']){
      for(const element of document.querySelectorAll('['+attr+']')){
        const node = element.getAttributeNode(attr);
        if(Object.hasOwn(labels,node.value))bindings.set(node,variants(node.value));
      }
    }
  }
  function setLanguage(next, ui){
    const menu = document.getElementById('language');
    const option = Array.from(menu.options).find(o=>o.value===next);
    if(!option)return;
    // Old snapshots only stored the speech code.
    ui ??= option.dataset.locale;
    if(!Object.hasOwn(localeIndex,ui))return;
    menu.value=next;
    const previous=translationIndex();
    code=next;
    document.documentElement.dataset.speech=code;
    locale=ui;
    if(previous===translationIndex())return;
    document.documentElement.lang=locale==='zh'?'zh-CN':locale;
    for(const [node,values] of bindings){
      if(!(node.ownerElement || node).isConnected) bindings.delete(node);
      else node.textContent=values[translationIndex()];
    }
    if(noticeState)renderNotice();
  }
  function errorLabel(node,message){
    const fallback = labels['本轮暂时未完成，可以继续输入文字或稍后再试。'];
    label(node,message,...(labels[message] || fallback));
  }
  let notice, noticeState, noticeDetail, noticeTimer;
  function createNotice(){
    const style=document.createElement('style');
    style.textContent=`
      #engineNotice {
        position:fixed; top:calc(env(safe-area-inset-top, 0px) + 12px); left:50%;
        transform:translateX(-50%); z-index:2147483647; pointer-events:none;
        box-sizing:border-box; width:max-content; max-width:min(92vw, 440px);
        padding:10px 16px; border-radius:24px; background:rgba(16,20,28,.94);
        color:#fff; font:500 14px/1.5 system-ui,sans-serif; overflow-wrap:anywhere;
        box-shadow:0 4px 16px #0004;
      }
      #engineNotice:not([hidden]) { display:flex; align-items:center; gap:10px; }
      #engineNotice[data-state="ready"] { color:#91f5bf; }
      #engineNotice[data-state="error"] { color:#ffb4b4; }
      #engineNotice[data-state="loading"]::before,
      #engineNotice[data-state="restarting"]::before {
        content:""; flex:none; width:14px; height:14px; border:2px solid #ffffff50;
        border-top-color:#fff; border-radius:50%; animation:engineSpin .8s linear infinite;
      }
      @keyframes engineSpin { to { transform:rotate(360deg); } }
    `;
    document.head.append(style);
    notice=document.createElement('div');
    notice.id='engineNotice';
    notice.setAttribute('role','status');
    notice.setAttribute('aria-live','polite');
    document.body.append(notice);
  }
  function renderNotice(){
    const detail=noticeDetail;
    let text;
    if(noticeState==='loading'){
      text=translate('正在加载模型，请稍候…');
      if(detail?.elapsed_s!=null)text+=' '+translate('已等待 {n} 秒').replace('{n}',detail.elapsed_s);
      if(detail?.estimate_s!=null)text+=' '+translate('预计约 {n} 秒').replace('{n}',detail.estimate_s);
    }else if(noticeState==='restarting'){
      text=translate('正在重启引擎并加载模型，请稍候…');
      const message=typeof detail==='string'?detail:detail?.message;
      if(message)text+=' '+translate(message);
    }else if(noticeState==='ready')text=translate('引擎已就绪');
    else text=translate(detail?.message || '引擎重启失败，请查看日志');
    if(notice.textContent!==text)notice.textContent=text;
  }
  function engineNotice(state,detail){
    clearTimeout(noticeTimer);
    if(state==='hide'){
      noticeState=noticeDetail=null;
      if(notice)notice.hidden=true;
      return;
    }
    if(!notice)createNotice();
    if(state!==noticeState){
      noticeState=state;
      notice.dataset.state=state;
      notice.hidden=false;
    }
    noticeDetail=detail;
    renderNotice();
    if(state==='ready' || state==='error')
      noticeTimer=setTimeout(()=>engineNotice('hide'),state==='ready'?2500:8000);
  }
  function engineWait(loading){
    if(loading)engineNotice('loading',loading);
    else if(noticeState==='loading')engineNotice('hide');
  }
  return {init,label,translate,setLanguage,errorLabel,engineNotice,engineWait,get code(){return code}};
})();
