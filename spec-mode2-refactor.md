# モード2改修 要件定義書

## 改修の目的

既存のモード2(SRT編集)を「整形+カット判定」特化に改修する。
将来モード3(結合判定)を別途新設する前提なので、結合機能は廃止。

## 変更内容サマリ

| 機能 | 改修前 | 改修後 |
|---|---|---|
| 整形(書き言葉化) | ✅ | ✅(維持) |
| 補完( ) | ✅ | ✅(維持) |
| 誤変換修正 | ✅ | ✅(維持) |
| `[CUT]` マーカー | ❌ なし | ✅ **追加** |
| `[MERGE→N]` マーカー | ✅ | ❌ **廃止** |
| カット用英語指示書出力 | ❌ なし | ✅ **追加** |

## 改修後のワークフロー

```
1. Vrewで動画アップ → 無音削除 → SRT出力(original.srt)
   ↓
2. ★モード2改修版で処理
   入力: original.srt
   出力:
   - formatted_with_cuts.srt(整形+[CUT]マーカー付き)
   - cut_instructions_en.txt(Vrewエージェント用英語指示書)
   - original.srt(コピー、参照用)
   ↓
3. Shadさんが校正
   - 整形結果の確認・修正
   - [CUT]マーカーの追加・削除
   ↓
4. 修正済みSRTをVrewに読み込み(編集前)
   ↓
5. Vrewエージェントに英語指示書を投入
   ↓
6. エージェントが [CUT] 付きクリップを後ろから削除
   ↓
7. カット完了 → 後続作業へ
```

## モード2改修版の処理ルール

### レベル1: 整形(全ブロック自動適用)

既存のルールを維持:

**口癖・繋ぎ言葉の削除:**
- まず / じゃあ / ね / やっぱり / 正直 / ちょっと / はい / なので

**語尾変換:**
- ~なんですけれども → ~ですが
- ~なんですよ → (削除 or ~です)
- ~なくて → ~ない
- ~って(引用) → ~と
- させていただきます → します

**誤変換修正(辞書参照):**
config.yaml の corrections を使用

### レベル2: 意味明確化(補完)

既存のルールを維持:
- ルール1: 主語補完 → ( )マーカー
- ルール2: 意図明確化 → ( )マーカー
- ルール3: 話題転換時の補足 → ( )マーカー
- ルール4: カジュアル補足 → ( )マーカー

### レベル3: カット判定(新規追加)

カット候補ブロックに `[CUT] 理由` マーカーを付ける。

**カット対象:**

| 種類 | 例 |
|---|---|
| 収録テイクの独白 | 「どうぞ」「よろしくお願いします」「はいはい」 |
| 完全重複 | 同じ内容のブロックが2回以上 |
| 言い直し前 | 後で同じ内容を完成形で言い直してる場合の前者 |
| 言い淀み・ノイズ | 「えーっと」「あー」「ん?んんんん」 |
| 目次スライドの案内 | 「目次はこちらになります」 |
| 意味不明な繋ぎ | 「次に私たち」(後続なし) |
| 重複した挨拶 | 「ありがとうございました」が連続 |

**カット判定の方針:**
- 迷ったら残す(過剰カット回避)
- カット候補は元の10〜15%程度を目安
- 元動画は保持されるので過度に慎重になる必要はない

### 廃止: [MERGE→N] マーカー

廃止理由: 結合判定はモード3(将来新設)で扱う。
モード2では結合関連の処理を一切行わない。

### 廃止しないもの

- 整形 ✅
- 補完( ) ✅

## 出力ファイル

```
workspace/output/{元ファイル名}_formatted/
├── formatted_with_cuts.srt    # 整形+[CUT]マーカー付き(Shadさんが校正)
├── cut_instructions_en.txt    # Vrewエージェント用英語指示書
└── original.srt               # 元のSRT(参照用)
```

## 出力例

### formatted_with_cuts.srt

```
1
00:00:00,000 --> 00:00:01,680
"こんにちは!"
[CUT] #3のオープニングと重複

2
00:00:01,680 --> 00:00:05,120
会社員が稼げない理由は思考が違うから

3
00:00:05,120 --> 00:00:06,840
こんにちは、アランです

4
00:00:06,840 --> 00:00:14,450
本日は私の経験も踏まえて事業で稼げない理由を解説します

...

13
00:00:30,340 --> 00:00:31,760
早速行きましょう
[CUT] 繋ぎ発話のみ

14
00:00:31,760 --> 00:00:32,400
どうぞ
[CUT] 収録テイクの独白

...

74
00:03:32,000 --> 00:03:39,590
(ファミリーマート)株式を伊藤忠商事が33%持っていて

83
00:04:03,000 --> 00:04:06,000
稟議とかになると(押印が)役員まで行きますよね

...

233
00:10:55,000 --> 00:10:58,000
本日もありがとうございます
[CUT] #232と重複
```

### cut_instructions_en.txt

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
   - Renumber clips sequentially starting from 1

## Note:
The [CUT] markers are followed by reasons in Japanese
(e.g., "[CUT] 収録テイクの独白").
These reasons explain why each clip should be cut.

## Expected outcome:
- Total clips marked for deletion: {cut_count}
- Video duration will be reduced accordingly.
```

## 技術実装

### ファイル変更

```
~/Documents/Claude/video-cutter/
├── app/
│   ├── srt_formatter.py    ← 修正(MERGEロジック削除、CUT追加)
│   ├── main.py             ← 修正(出力ファイル追加)
│   └── ...
├── static/
│   ├── index.html          ← 修正(モード2の説明文更新)
│   └── app.js              ← 修正(出力ファイル表示)
├── config.yaml             ← 修正(プロンプト更新、cut_judgment追加)
└── ...
```

### config.yaml の変更

**既存の format_prompt を更新**: MERGEルール削除、CUTルール追加

```yaml
format_prompt: |
  以下は日本語動画の文字起こしSRTの各ブロックです。
  あなたは編集者として:
  1. 読みやすい書き言葉に整形
  2. 必要に応じて主語・意図・前提を補完
  3. カット候補に [CUT] マーカーを付ける

  ## レベル1: 機械的整形(全ブロック適用)
  
  削除する口癖: まず / じゃあ / ね / やっぱり / 正直 / ちょっと / はい / なので
  
  語尾変換:
  ~なんですけれども → ~ですが
  ~なんですよ → (削除 or ~です)
  ~なくて → ~ない
  ~って(引用) → ~と
  ~みたいな → ~のような
  させていただきます → します
  
  誤変換修正: {corrections}

  ## レベル2: 意味明確化( )補完
  
  ### ルール1: 主語補完
  例: 徐々にやっていくうちに → 徐々に(事業を)やっていくうちに
  
  ### ルール2: 意図明確化
  例: 人のせいにするのがストレス発散なら 
      → 人のせいにする(目的が)ストレス発散なら
  
  ### ルール3: 話題転換時の前提補足
  例: 主語を自分に変えるのが大切
      → ですので、(事業家思考は)主語を自分に変えるのが大切
  
  ### ルール4: カジュアル補足
  例: 株式を伊藤忠商事が33%持っていて
      → (ファミリーマート)株式を伊藤忠商事が33%持っていて

  ## レベル3: カット判定 [CUT] マーカー(新規)
  
  以下のいずれかに該当するブロックには cut_reason を設定する:
  
  - 収録テイクの独白(「どうぞ」「よろしくお願いします」)
  - 完全重複(同じ内容が2回以上)
  - 言い直し前(後で同じ内容を完成形で言い直す場合の前者)
  - 言い淀み・ノイズ(「えーっと」「ん?んんんん」)
  - 目次スライドの案内のみ
  - 意味不明な繋ぎ(後続がない)
  - 重複した挨拶
  
  カット判定の方針:
  - 迷ったら残す
  - カット候補は元の10〜15%が目安

  ## 絶対にやってはいけないこと
  - 要約、ニュアンス変更
  - 強調「」!の追加(人間の領域)
  - 具体的な数字、固有名詞、例え話の削除
  - 普通の説明文への過剰な整形
  - [MERGE]マーカー(廃止、結合は別モードで扱う)

  ## Shadさんの編集スタイル実例
  
  例1(主語補完): 
  原文: 徐々にやっていくうちに
  整形: 徐々に(事業を)やっていくうちに
  
  例2(意図明確化):
  原文: 人のせいにするのがストレス発散だったら
  整形: 人のせいにする(目的が)ストレス発散なら
  
  例3(話題転換の補足):
  原文: 主語を自分に変えるのが大切になってきます
  整形: ですので、(事業家思考は)主語を自分に変えるのが大切になってきます
  
  例4(セクション冒頭の補足):
  原文: おすすめ本一冊あります
  整形: (主体的思考に)おすすめ本一冊あります
  
  例5(カジュアル補足):
  原文: これ言える?会社は素晴らしいと思います
  整形: これ言える会社(社風)は素晴らしいと思います(僕は言えませんでした笑)
  
  例6(固有名詞の補足):
  原文: 株式を伊藤忠商事が33%持っていて
  整形: (ファミリーマート)株式を伊藤忠商事が33%持っていて
  
  例7(業務用語の補足):
  原文: 稟議とかになると役員まで行きますよね
  整形: 稟議とかになると(押印が)役員まで行きますよね
  
  例8(CUTマーカー):
  原文: どうぞ
  整形: どうぞ
  cut_reason: 収録テイクの独白
  
  例9(CUTマーカー、整形不要):
  原文: 何もそこまで成人何もそこまで成人君主に
  整形: そこまで聖人君子になろうとは言いません
  cut_reason: 言い直し

  ## 入力ブロック
  {blocks}

  ## 出力形式(JSONのみ、説明文なし)
  {
    "formatted": [
      {
        "index": 1,
        "text": "整形後テキスト(補完は( )で括る)",
        "cut_reason": null
      },
      {
        "index": 14,
        "text": "どうぞ",
        "cut_reason": "収録テイクの独白"
      }
    ]
  }
```

**注: merge_with フィールドは削除**(廃止)

### srt_formatter.py の変更

```python
def format_srt(srt_content: str, config: dict) -> dict:
    """
    SRTを整形 + カット判定。
    
    Returns:
        {
            "formatted_srt": "整形+CUTマーカー付きSRT",
            "cut_count": カット候補数
        }
    """
    client = anthropic.Anthropic()
    blocks = parse_srt(srt_content)
    
    message = client.messages.create(
        model="claude-sonnet-4-5",
        max_tokens=16000,
        messages=[{
            "role": "user",
            "content": config["format_prompt"].format(
                blocks=json.dumps(blocks, ensure_ascii=False),
                corrections=json.dumps(config["corrections"], ensure_ascii=False)
            )
        }]
    )
    
    result = json.loads(message.content[0].text)
    
    # SRTを再構築(整形テキスト + [CUT]マーカー)
    formatted_srt = rebuild_srt(blocks, result["formatted"])
    
    # カット候補数をカウント
    cut_count = sum(1 for f in result["formatted"] if f.get("cut_reason"))
    
    return {
        "formatted_srt": formatted_srt,
        "cut_count": cut_count
    }


def rebuild_srt(original: list, formatted: list) -> str:
    """整形結果を元のSRT構造に戻す
    - 時刻は元のまま
    - テキストは整形後(補完( )含む)
    - cut_reason があれば [CUT] 理由 を追加
    - merge_with は廃止(削除)
    """
    fmt_dict = {f["index"]: f for f in formatted}
    
    output = []
    for block in original:
        idx = block["index"]
        f = fmt_dict.get(idx, {})
        text = f.get("text", '\n'.join(block["text_lines"]))
        cut_reason = f.get("cut_reason")
        
        output.append(str(idx))
        output.append(block["time"])
        output.append(text)
        
        if cut_reason:
            output.append(f"[CUT] {cut_reason}")
        
        output.append("")
    
    return "\n".join(output)


def generate_cut_instructions(cut_count: int) -> str:
    """Vrewエージェント用英語指示書を生成"""
    return f"""=== Vrew Agent Cut Instructions ===

Please delete all clips that have [CUT] marker in their captions.

## Important rules:

1. Process clips in REVERSE chronological order (latest time first).
   This prevents timestamp shifts from breaking subsequent operations.

2. For each clip with [CUT] marker in its caption:
   - Delete the entire clip (both video and audio)
   - The caption will be deleted along with it

3. After all deletions are complete:
   - Remove any remaining [CUT] marker text from captions
   - Renumber clips sequentially starting from 1

## Note:
The [CUT] markers are followed by reasons in Japanese
(e.g., "[CUT] 収録テイクの独白").
These reasons explain why each clip should be cut.

## Expected outcome:
- Total clips marked for deletion: {cut_count}
- Video duration will be reduced accordingly.
"""
```

### main.py のエンドポイント変更

```python
@app.post("/format-srt")
async def format_srt_endpoint(srt: UploadFile):
    content = (await srt.read()).decode('utf-8')
    config = load_config()
    
    # 整形+カット判定
    result = srt_formatter.format_srt(content, config)
    
    # 英語指示書生成
    instructions = srt_formatter.generate_cut_instructions(result["cut_count"])
    
    # 出力ファイル保存
    output_dir = f"workspace/output/{srt.filename}_formatted"
    os.makedirs(output_dir, exist_ok=True)
    
    with open(f"{output_dir}/formatted_with_cuts.srt", "w", encoding="utf-8") as f:
        f.write(result["formatted_srt"])
    
    with open(f"{output_dir}/cut_instructions_en.txt", "w", encoding="utf-8") as f:
        f.write(instructions)
    
    with open(f"{output_dir}/original.srt", "w", encoding="utf-8") as f:
        f.write(content)
    
    return {
        "status": "ok",
        "output_path": output_dir,
        "cut_count": result["cut_count"]
    }
```

### UI(完了画面)の変更

```
✅ 整形+カット判定 完了

整形済みブロック数: 220
カット候補: 18件

[ダウンロード] formatted_with_cuts.srt
[ダウンロード] cut_instructions_en.txt
[出力フォルダを開く]

次のステップ:
1. formatted_with_cuts.srt をテキストエディタで開く
2. 整形結果と [CUT] マーカーを確認・修正
   - 残したい [CUT] は行ごと削除
   - 追加したい [CUT] は手動で追加
3. 修正後のSRTをVrewに読み込み(編集前)
4. Vrewエージェントに cut_instructions_en.txt の内容を貼り付け
5. エージェントが [CUT] 付きクリップを削除
```

## 動作確認テスト

- [ ] SRTをアップロードして処理が完走する
- [ ] formatted_with_cuts.srt が出力される
- [ ] cut_instructions_en.txt が出力される
- [ ] [MERGE→N] マーカーが**含まれていない**(廃止確認)
- [ ] [CUT] マーカーが適切なブロックに付いている
- [ ] 整形(書き言葉化)が機能している
- [ ] 補完( )が機能している
- [ ] ブロック番号・時刻が元と完全一致
- [ ] 既存のモード1(動画自動カット)が壊れていない
- [ ] テストSRT(214ブロック)で カット候補が15〜30件

## Claude Codeへの依頼プロンプト

```
既存のvideo-cutterのモード2(SRT編集)を改修してください。

改修内容:
1. [MERGE→N] マーカー機能を完全廃止(将来モード3で別途実装予定)
2. [CUT] マーカー機能を新規追加
3. Vrewエージェント用英語指示書(cut_instructions_en.txt)を新規出力

詳細は spec-mode2-refactor.md を参照してください。

実装手順:
1. config.yaml の format_prompt を更新
   - MERGEルール削除
   - CUTルール追加
   - 例8, 例9(CUT判定の例)を追加
2. app/srt_formatter.py を修正
   - rebuild_srt() から merge_with 関連のコード削除
   - cut_reason 関連のコード追加
   - generate_cut_instructions() 関数を追加
3. app/main.py を修正
   - 出力ファイルに cut_instructions_en.txt を追加
   - レスポンスに cut_count を追加
4. static/app.js を修正(完了画面の表示)
   - cut_count 表示
   - cut_instructions_en.txt のダウンロードボタン追加
5. README を更新

重要な制約:
- モード1(動画自動カット)、モード2の整形・補完機能は壊さない
- 元のSRTのブロック番号・時刻は変更しない
- [CUT]マーカーはマーカー追加のみ(ブロック削除はしない)
- カット候補は元の10〜15%程度

動作確認:
- 既存のモード1が壊れていないこと
- 整形+補完( )が機能すること
- [CUT]マーカーが適切に付くこと
- [MERGE→N]が一切出力されないこと
- テストSRTで動作確認

完了後、起動方法を教えてください。
```
