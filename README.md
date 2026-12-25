# photo-workflow-kit

**English** | [中文](#中文) | [日本語](#日本語)

A working example of a photo workflow, from thousands of unsorted photos to a published gallery: **organize → pick → choose → post → publish**. A program narrows the photos down, an AI looks at what is left, and you make the final choice on a simple screen.

It is not a finished app. Everyone's folders, computer and publishing sites are different, so **you give this repository to your coding agent** (Claude Code, Codex, Cursor and so on) and it rebuilds the parts you need. The other documents and the screens are in Japanese. You don't need to read them, because your agent will. Paste this:

> Read AGENTS.md in https://github.com/tomo3141592653/photo-workflow-kit and rebuild this photo workflow for my setup, with everything in English. Look at my environment first, then ask me what you need to know.

To try it first with computer-generated pictures, install [uv](https://docs.astral.sh/uv/), clone the repository, run `uv run python -m kit demo` and open http://127.0.0.1:8765/ . Your original photos are only read, never moved or changed.

Stuck, or built something others could use? [Open an issue](https://github.com/tomo3141592653/photo-workflow-kit/issues) or send a pull request, in any language. Please leave out private photos, names and folder paths.

![The choosing screen. Chosen photos are circled in red, rejected ones are crossed out](docs/screen.jpg)

## 中文

这是一套照片工作流程的示例，从积攒的大量照片到发布成相册：**整理 → 挑选 → 决定 → 发布 → 展示**。程序先缩小范围，AI 再逐张看剩下的照片，最后由你在一个简单的页面上决定。

它不是装好就能用的成品。每个人的文件夹、电脑和发布平台都不一样，所以请**把这个仓库交给你的编程 AI**（Claude Code、Codex、Cursor 等），让它按你的情况改写需要的部分。其他文档和页面是日文的，由 AI 来读，你不需要看懂。把下面这段话发给它：

> 请阅读 https://github.com/tomo3141592653/photo-workflow-kit 里的 AGENTS.md，按我的环境改写这套照片工作流程，界面和说明全部用中文。先了解我的环境，再问我需要确认的问题。

想先试试的话，安装 [uv](https://docs.astral.sh/uv/)，克隆仓库，运行 `uv run python -m kit demo`，然后打开 http://127.0.0.1:8765/ 。试用时使用的是程序生成的图片。你的原始照片只会被读取，不会被移动或修改。

遇到问题，或者做出了对别人也有用的改动，欢迎[提 issue](https://github.com/tomo3141592653/photo-workflow-kit/issues) 或发 pull request，用什么语言都可以。请不要附上私人照片、人名和文件夹路径。

## 日本語

撮りためた写真を、**整理する → 選ぶ → 採用する → 投稿する → サイトに載せる** までの一式です。

そのまま使う完成品ではなく、見本です。写真の置き場、OS、枚数、投稿先は人によって違うので、**コーディング AI（Claude Code、Codex、Cursor など）にこのリポジトリを読ませて、自分の環境に合わせて作り変えて**使ってください。

### 始め方

AI に、このリポジトリを渡してこう頼みます。

> https://github.com/tomo3141592653/photo-workflow-kit の AGENTS.md を読んで、私の写真の環境に合わせて作り変えて。まず環境を調べて、分からないことを聞いて。

AI は写真の置き場や投稿先を聞いてから、使う部分を選び、足りない部分を作ります。

先に動くところを見たいときは、[uv](https://docs.astral.sh/uv/) を入れて次を動かします。コンピューターが描いた絵で、一通り試せます。

```bash
uv run python -m kit demo
```

http://127.0.0.1:8765/ を開きます。

### 流れ

| 段 | すること | 見本 | 考え方 |
|---|---|---|---|
| 1 整理する | 写真の台帳を作る。元のファイルは動かさない | `kit/index.py` `kit/embed.py` `kit/match.py` `kit/stars.py` | [docs/1-organize.md](docs/1-organize.md) |
| 2 選ぶ | プログラムが見られる枚数まで減らし、AI が目で見て残す | `kit/pick.py` | [docs/2-pick.md](docs/2-pick.md) |
| 2b 好みを学ばせる | 本人が出した写真から、その人専用のモデルを作る | `kit/learn.py` | [docs/2b-learn.md](docs/2b-learn.md) |
| 3 採用する | 人が画面で見て、採用か見送りを決める | `web/index.html` | [docs/3-choose.md](docs/3-choose.md) |
| 4 投稿する | 前に出した写真と見比べて、投稿先へ送る | `web/post.html` `kit/publishers/` | [docs/4-post.md](docs/4-post.md) |
| 5 サイトに載せる | 投稿した写真を見せるページ | `site-template/` | [docs/5-site.md](docs/5-site.md) |

クラウドのお気に入りの読み取り、顔での仕分け、加工などは、コードを付けずに [docs/6-more.md](docs/6-more.md) に作り方を書きました。

全部を使う必要はありません。Lightroom で整理が済んでいるなら 2 から、投稿先がインスタグラムだけなら 5 は要りません。

### もとになった仕組み

平田朋義さんが、約41万枚の写真から写真サイト [tomoπgraphy](https://tomo3141592653.github.io/tomopigraphy/) に載せる写真を選ぶために、AI のアユムと一緒に使っている仕組みです。毎日どう選んでいるかは[この記事](https://tomo3141592653.github.io/self-driving-ai-prototype/articles/daily-photo-picking.html)に書きました。

このリポジトリは、そこで分かったことをもとに、個人の環境に頼る部分を外して書き直したものです。平田さんの写真や設定は入っていません。

### 気を付けること

- 採用と投稿の画面にはログインがありません。自分のパソコンの中だけで開く設定になっています。スマートフォンからは Tailscale などで開きます。やり方と、インターネットに公開するときの注意は [docs/3-choose.md](docs/3-choose.md) にあります
- 見本は元の写真を読むだけで、消したり書き換えたりしません
- 投稿する画像からは、位置情報などのメタデータを落とします

### 困ったら

動かない所、分かりにくい所、ほかの人にも役立ちそうな改良は、[issue](https://github.com/tomo3141592653/photo-workflow-kit/issues) か pull request で教えてください。何語でも構いません。AI に書かせても大丈夫です。人に見せたくない写真、人の名前、フォルダの場所は載せないでください。

MIT License
