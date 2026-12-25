# photo-workflow-kit

撮りためた写真を、**整理する → 選ぶ → 採用する → 投稿する → サイトに載せる** までの一式です。

そのまま使う完成品ではなく、見本です。写真の置き場、OS、枚数、投稿先は人によって違うので、**コーディング AI（Claude Code、Codex、Cursor など）にこのリポジトリを読ませて、自分の環境に合わせて作り変えて**使ってください。

![採用の画面。採用した写真には赤い丸、見送った写真には斜線が付く](docs/screen.jpg)

## 始め方

AI に、このリポジトリを渡してこう頼みます。

> このリポジトリの AGENTS.md を読んで、僕の写真の環境に合わせて作り変えて。まず僕の環境を調べて、分からないことを聞いて。

AI は写真の置き場や投稿先を聞いてから、使う部分を選び、足りない部分を作ります。

先に動くところを見たいときは、[uv](https://docs.astral.sh/uv/) を入れて次を動かします。コンピューターが描いた絵で、一通り試せます。

```bash
uv run python -m kit demo
```

http://127.0.0.1:8765/ を開きます。

## 流れ

| 段 | すること | 見本 | 考え方 |
|---|---|---|---|
| 1 整理する | 写真の台帳を作る。元のファイルは動かさない | `kit/index.py` `kit/embed.py` | [docs/1-organize.md](docs/1-organize.md) |
| 2 選ぶ | プログラムが見られる枚数まで減らし、AI が目で見て残す | `kit/pick.py` | [docs/2-pick.md](docs/2-pick.md) |
| 2b 好みを学ばせる | 本人が出した写真から、その人専用のモデルを作る | `kit/learn.py` | [docs/2b-learn.md](docs/2b-learn.md) |
| 3 採用する | 人が画面で見て、採用か見送りを決める | `web/index.html` | [docs/3-choose.md](docs/3-choose.md) |
| 4 投稿する | 前に出した写真と見比べて、投稿先へ送る | `web/post.html` `kit/publishers/` | [docs/4-post.md](docs/4-post.md) |
| 5 サイトに載せる | 投稿した写真を見せるページ | `site-template/` | [docs/5-site.md](docs/5-site.md) |

お気に入りの星の読み取り、顔での仕分け、加工などは、コードを付けずに [docs/6-more.md](docs/6-more.md) に作り方を書きました。

全部を使う必要はありません。Lightroom で整理が済んでいるなら 2 から、投稿先がインスタグラムだけなら 5 は要りません。

## もとになった仕組み

平田朋義さんが、約41万枚の写真から写真サイト [tomoπgraphy](https://tomo3141592653.github.io/tomopigraphy/) に載せる写真を選ぶために、AI のアユムと一緒に使っている仕組みです。毎日どう選んでいるかは[この記事](https://tomo3141592653.github.io/self-driving-ai-prototype/articles/daily-photo-picking.html)に書きました。

このリポジトリは、そこで分かったことをもとに、個人の環境に頼る部分を外して書き直したものです。平田さんの写真や設定は入っていません。

## 気を付けること

- 採用と投稿の画面にはログインがありません。自分のパソコンの中だけで開く設定になっています。スマートフォンから見たいときは [docs/3-choose.md](docs/3-choose.md) を読んでください
- 見本は元の写真を読むだけで、消したり書き換えたりしません
- 投稿する画像からは、位置情報などのメタデータを落とします

MIT License
