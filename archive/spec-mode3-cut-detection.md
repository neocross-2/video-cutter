# video-cutter モード3: カット判定モード 要件定義書

## この文書の目的

video-cutter に「モード3: カット判定モード」を新設する。

元SRTから不要部分を判定して [CUT] マーカー付きSRTと
Vrewエージェント用の英語指示書を出力するツール。

## 設計思想

### Vrewエージェントとの分業

Vrewには既にAIエージェント機能(ベータ)があり、
チャット形式の指示で動画編集を実行できる。

ただしVrewエージェントは:
- ✅ 時刻指定のクリップ削除は確実
- ✅ 順序指定の複数操作は実行可能
- ⚠️ ピンポイント検索(「やっぱり」全削除など)は精度が低い
- ⚠️ ベータ版なので日本語の細かい判断は弱い

そこで:
- **モード3のAI**: SRT全体を見て、文脈判断でカット候補を判定
- **Shadさん**: [CUT] マーカーを確認・修正
- **Vrewエージェント**: 確定した [CUT] マーカー付きSRTを見て削除実行

### 役割分担

| 担当 | やること |
|---|---|
| **モード3のAI** | カット候補を [CUT] マーカーで提案、英語指示書を生成 |
| **Shadさん** | [CUT] マーカーの追加・削除で最終判断 |
| **Vrewエージェント** | [CUT] マーカー付きクリップを後ろから削除 |

## 運用フロー

```
1. Vrewで元動画アップ
2. 無音削除(Vrewの機能)
3. 文字起こし
4. SRTエクスポート(original.srt)
   ↓
5. ★ モード3で処理
   - srt_with_cuts.srt([CUT]マーカー付き) を生成
   - vrew_instructions.txt(英語指示書) を生成
   ↓
6. ★ Shadさんが srt_with_cuts.srt を確認・修正
   - 残したい [CUT] は手動で削除
   - 追加したい [CUT] は手動で追加
   ↓
7. 修正済みSRTをVrewに読み込み(編集前)
   ↓
8. Vrewエージェントに英語指示書を投入
   "Please delete all clips marked with [CUT]..."
   ↓
9. エージェントが [CUT] 付きクリップを後ろから削除
   ↓
10. カット完了 → 後続作業へ(モード2で整形、または手動編集)
```

## 入出力仕様

### 入力

- **SRTファイル1つ**(Vrewから出力された元SRT)
- 整形・統合は不要、生のままでOK

### 出力

`workspace/output/{filename}_cuts/` に以下を保存:

```
workspace/output/思考が違うと稼げない_cuts/
├── srt_with_cuts.srt        # [CUT]マーカー付きSRT(Shadさんが確認・修正)
├── vrew_instructions.txt    # Vrewエージェント用英語指示書
└── original.srt             # 元のSRT(参照用)
```

## カット判定ルール

### 判定対象(これらに [CUT] マーカーを付ける)

| 種類 | 例 | 判定基準 |
|---|---|---|
| **収録テイクの独白** | 「どうぞ」「よろしくお願いします」「はいはい」 | 本編と無関係な収録時の発話 |
| **完全重複** | 同じ内容のブロックが2回以上ある | 連続 or 近接で内容がほぼ同じ |
| **言い直し前** | 後で同じ内容を完成形で言い直してる場合の前者 | 5ブロック以内に類似テキスト |
| **言い淀み・ノイズ** | 「えーっと」「あー」「ん?んんんん」 | 意味を成さない発話 |
| **目次スライドの案内** | 「目次はこちらになります」 | 内容説明がなく次に繋がるだけ |
| **意味不明な繋ぎ** | 「次に私たち」(後続が無い) | 文として成立してない |
| **重複した挨拶** | 末尾に「ありがとうございました」が2回ある等 | 同じ内容の繰り返し |

### 判定しない(残す)

- 主題、結論、リスト項目
- 具体例、数字、固有名詞を含む文
- 話者の経験談
- 多少冗長でも本編の流れの一部
- 普通の繋ぎ言葉(「では」「なので」など)

### 判定の慎重さ

- **迷ったら残す**(過剰カットを避ける)
- **元動画は保持される**ので、後で復元できないわけではない
- ただし**カットマーカーが多すぎると校正が大変**なので、明確なものだけ

## 出力例

### srt_with_cuts.srt

```
1
00:00:00,000 --> 00:00:01,680
こんにちは

2
00:00:01,680 --> 00:00:05,120
会社員が稼げない理由は
思考が違うから

...

13
00:00:30,340 --> 00:00:31,760
早速行きましょう
[CUT] 繋ぎ発話

14
00:00:31,760 --> 00:00:32,400
どうぞ
[CUT] 収録テイクの独白

15
00:00:37,400 --> 00:00:39,410
よろしくお願いします
[CUT] 収録テイクの独白

...

197
00:09:45,000 --> 00:09:50,000
何もそこまで成人何もそこまで成人君主になろうとは言いません
[CUT] 言い直し

...

233
00:10:55,000 --> 00:10:58,000
本日もありがとうございます
[CUT] #232と重複
```

### vrew_instructions.txt

```
=== Vrew Agent Cut Instructions ===

Please delete all clips that have [CUT] marker in their captions.

## Important rules:

1. Process clips in REVERSE chronological order (latest time first).
   This prevents timestamp shifts from breaking subsequent operations.

2. For each clip with [CUT] marker in its caption:
   - Delete the entire clip (both video and audio)
   - The caption will be deleted along with it

3. After all deletions are complete:
   - Remove any remaining [CUT] marker text from captions
     (in case any clips were not deleted)
   - Renumber clips sequentially starting from 1

## Note:
The [CUT] markers are followed by reasons in Japanese
(e.g., "[CUT] 収録テイクの独白").
These reasons explain why each clip should be cut,
and should all be removed from final captions.

## Expected outcome:
- Total clips before: [N]
- Total clips marked for deletion: [M]  
- Total clips after deletion: [N - M]
- Video duration will be reduced accordingly.
```

## 技術実装

### ファイル追加・変更

```
~/Documents/Claude/video-cutter/
├── app/
│   ├── ...(既存)
│   └── srt_cutter.py      ← 新規: モード3のロジック
├── static/
│   ├── index.html         ← 修正: モード選択にモード3追加
│   └── app.js             ← 修正: モード3の処理追加
└── config.yaml            ← 修正: cut_judgment_prompt 追加
```

### srt_cutter.py 骨格

```python
import anthropic
import json
import yaml

def detect_cuts(srt_content: str, config: dict) -> dict:
    """
    SRTを分析してカット候補を判定。
    
    Returns:
        {
            "cuts": [
                {"index": 14, "reason": "収録テイクの独白"},
                {"index": 22, "reason": "言い直し"},
                ...
            ]
        }
    """
    client = anthropic.Anthropic()
    blocks = parse_srt(srt_content)
    
    message = client.messages.create(
        model="claude-sonnet-4-5",
        max_tokens=8000,
        messages=[{
            "role": "user",
            "content": config["cut_judgment_prompt"].format(
                blocks=json.dumps(blocks, ensure_ascii=False)
            )
        }]
    )
    
    return json.loads(message.content[0].text)

def add_cut_markers(srt_content: str, cuts: list) -> str:
    """元のSRTに [CUT] マーカーを追加した版を生成"""
    blocks = parse_srt(srt_content)
    cut_dict = {c["index"]: c["reason"] for c in cuts}
    
    output_lines = []
    for block in blocks:
        # 元のブロック出力
        output_lines.append(str(block["index"]))
        output_lines.append(block["time"])
        output_lines.extend(block["text_lines"])
        
        # [CUT] マーカーを追加
        if block["index"] in cut_dict:
            output_lines.append(f"[CUT] {cut_dict[block['index']]}")
        
        output_lines.append("")  # ブロック区切り
    
    return "\n".join(output_lines)

def generate_vrew_instructions(cuts: list) -> str:
    """Vrewエージェント用英語指示書を生成"""
    template = """=== Vrew Agent Cut Instructions ===

Please delete all clips that have [CUT] marker in their captions.

## Important rules:

1. Process clips in REVERSE chronological order (latest time first).
   This prevents timestamp shifts from breaking subsequent operations.

2. For each clip with [CUT] marker in its caption:
   - Delete the entire clip (both video and audio)
   - The caption will be deleted along with it

3. After all deletions are complete:
   - Remove any remaining [CUT] marker text from captions
     (in case any clips were not deleted)
   - Renumber clips sequentially starting from 1

## Note:
The [CUT] markers are followed by reasons in Japanese
(e.g., "[CUT] 収録テイクの独白").
These reasons explain why each clip should be cut,
and should all be removed from final captions.

## Expected outcome:
- Total clips marked for deletion: {cut_count}
- Video duration will be reduced accordingly.
"""
    return template.format(cut_count=len(cuts))
```

### カット判定プロンプト(config.yaml)

```yaml
cut_judgment_prompt: |
  以下は日本語動画の文字起こしSRTの各ブロックです。
  視聴者にとってテンポが良くなるよう、削除すべきブロックを
  判定してください。
  
  ## 削除対象(以下のいずれかに該当する場合)
  
  ### 収録テイクの独白
  「どうぞ」「よろしくお願いします」「はいはい」など、
  本編と無関係な収録時の発話。
  
  ### 完全重複
  同じ内容のブロックが連続または近接して2回以上ある場合の後者。
  
  ### 言い直し前
  5ブロック以内に類似テキストがあり、後者の方が完成度が高い場合の前者。
  
  ### 言い淀み・ノイズ
  「えーっと」「あー」「ん?んんんん」など、
  意味を成さない発話のみのブロック。
  
  ### 目次スライドの案内
  「目次はこちらになります」など、内容説明がなく次に繋がるだけ。
  
  ### 意味不明な繋ぎ
  「次に私たち」のように後続がない、文として成立してない発話。
  
  ### 重複した挨拶
  末尾に「ありがとうございました」が2回ある等。
  
  ## 削除しない(残す)
  
  - 主題、結論、リスト項目
  - 具体例、数字、固有名詞を含む文
  - 話者の経験談
  - 多少冗長でも本編の流れの一部
  - 普通の繋ぎ言葉(「では」「なので」など)
  
  ## 判定の方針
  
  - **迷ったら残す**(過剰カットを避ける)
  - 明確に該当するもののみ削除候補とする
  - カット候補は元の10〜15%程度が適切な目安
  
  ## 入力ブロック
  {blocks}
  
  ## 出力形式(JSONのみ、説明文なし)
  {
    "cuts": [
      {"index": 14, "reason": "収録テイクの独白"},
      {"index": 22, "reason": "言い直し前"},
      {"index": 197, "reason": "言い直し"},
      {"index": 233, "reason": "完全重複"}
    ]
  }
  
  reason は日本語で簡潔に書く(20字以内が目安)。
```

### main.py のエンドポイント

```python
@app.post("/detect-cuts")
async def detect_cuts_endpoint(srt: UploadFile):
    """SRTを受け取って [CUT] マーカー付きSRTと指示書を生成"""
    content = (await srt.read()).decode('utf-8')
    config = load_config()
    
    # AIでカット判定
    result = srt_cutter.detect_cuts(content, config)
    cuts = result["cuts"]
    
    # 出力ファイル生成
    srt_with_cuts = srt_cutter.add_cut_markers(content, cuts)
    instructions = srt_cutter.generate_vrew_instructions(cuts)
    
    # 保存
    output_dir = f"workspace/output/{srt.filename}_cuts"
    os.makedirs(output_dir, exist_ok=True)
    
    with open(f"{output_dir}/srt_with_cuts.srt", "w", encoding="utf-8") as f:
        f.write(srt_with_cuts)
    with open(f"{output_dir}/vrew_instructions.txt", "w", encoding="utf-8") as f:
        f.write(instructions)
    with open(f"{output_dir}/original.srt", "w", encoding="utf-8") as f:
        f.write(content)
    
    return {
        "status": "ok",
        "output_path": output_dir,
        "cut_count": len(cuts)
    }
```

### UI: モード選択(index.html)

既存のモード1(動画カット)、モード2(SRT編集)に加えて、
モード3を追加。デフォルトはモード3に変更。

```html
<div class="mode-selector">
  <h2>モードを選択</h2>
  
  <label class="mode-card selected">
    <input type="radio" name="mode" value="cut-detect" checked>
    <div>
      <h3>カット判定(推奨)</h3>
      <p>SRTからカット候補を判定し、Vrewエージェント用の指示書を生成</p>
      <p class="input-info">入力: SRTのみ</p>
    </div>
  </label>
  
  <label class="mode-card">
    <input type="radio" name="mode" value="format">
    <div>
      <h3>SRT編集</h3>
      <p>SRTを書き言葉に整形・補完</p>
      <p class="input-info">入力: SRTのみ</p>
    </div>
  </label>
  
  <label class="mode-card">
    <input type="radio" name="mode" value="cut">
    <div>
      <h3>動画自動カット</h3>
      <p>AIが削除候補を判定して動画を自動カット</p>
      <p class="input-info">入力: mp4 + SRT</p>
    </div>
  </label>
</div>
```

## 完了画面で表示する情報

```
✅ カット判定完了

元のブロック数: 240
カット候補: 18件

[ダウンロード] srt_with_cuts.srt
[ダウンロード] vrew_instructions.txt
[出力フォルダを開く]

次のステップ:
1. srt_with_cuts.srt をテキストエディタで開く
2. [CUT] マーカーを確認・修正
   - 残したい [CUT] は行ごと削除
   - 追加したい場合は手動で [CUT] 理由 を追加
3. 修正後のSRTをVrewに読み込み
4. Vrewエージェントに vrew_instructions.txt の内容を貼り付け
```

## 動作確認テスト

- [ ] SRTをアップロードして処理が完走する
- [ ] srt_with_cuts.srt が出力される
- [ ] vrew_instructions.txt が出力される
- [ ] [CUT] マーカーが適切なブロック(独白、言い直し、重複)に付いている
- [ ] 本題のブロックには [CUT] が付いていない
- [ ] カット数が元の10〜15%程度
- [ ] 時刻情報が元と完全一致
- [ ] ブロック番号が元と完全一致(削除はしてない)
- [ ] 既存のモード1、モード2が壊れていない
- [ ] テストSRT(思考が違うと稼げない.srt 240ブロック)で
     カット候補が15〜30件出る

## Claude Codeへの依頼プロンプト

```
既存のvideo-cutterに「モード3: カット判定モード」を追加してください。

既存のモード1(動画自動カット)、モード2(SRT編集)は一切変更せず、
3モードで共存させます。
デフォルトはモード3(カット判定)が選択された状態にしてください。

詳細は spec-mode3-cut-detection.md を参照してください。

このモードの目的:
SRTからカット候補を判定し、
[CUT] マーカー付きSRT + Vrewエージェント用英語指示書 を生成する。
Shadさんが [CUT] マーカーを確認・修正した後、
Vrewエージェントに指示書を投入してカット実行する。

実装順序:
1. config.yaml に cut_judgment_prompt を追加
2. app/srt_cutter.py を新規作成
   - detect_cuts(): AIでカット判定
   - add_cut_markers(): SRTに [CUT] マーカー追加
   - generate_vrew_instructions(): 英語指示書生成
3. app/main.py に /detect-cuts エンドポイントを追加
4. static/index.html にモード3を追加(デフォルト選択)
5. static/app.js にモード3の処理ロジック追加
6. README にモード3の使い方を追記

重要な制約:
- 元のSRTのブロック番号・時刻は一切変更しない
- [CUT] マーカーは「ブロック削除」ではなく「マーカー追加」のみ
- カット実行はVrewエージェントに任せる(モード3はやらない)
- 過剰カットを避ける(迷ったら残す)
- カット候補は元の10〜15%程度を目安に

動作確認:
- 既存のモード1、モード2が壊れていないこと
- ブロック番号・時刻が元SRTと完全一致すること
- [CUT] マーカーが適切なブロックに付いていること
- 英語指示書が正しく生成されること
- テストSRT(思考が違うと稼げない.srt)で動作確認

完了後、起動方法と使い方を教えてください。
```

## 想定タイムライン

| 時間 | 工程 |
|---|---|
| 0〜30分 | Claude Code実装 |
| 30〜35分 | サーバー起動、ブラウザ確認 |
| 35〜45分 | テストSRTで動作確認 |
| 45分〜 | Vrewエージェントとの連携テスト |
