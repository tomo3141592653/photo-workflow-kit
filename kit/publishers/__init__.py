"""投稿先の部品。1つのファイルに publish と unpublish を書き、config.toml の publishers にファイル名を足す
LABEL は画面に出す名前
部品だけの設定は、config.toml に [ファイル名] の節を作って書く（鍵は書かない）

publish(cfg, photo, make) -> (公開した場所の URL, 投稿先での番号)
    photo: {"id", "title", "taken"}   make(長い辺): メタデータを落とした JPEG のバイト列
    失敗したら例外を出す（出さずに戻ると投稿済みになる）
    同じ id で2回呼ばれても、二重に投稿しない
unpublish(cfg, id, remote)
    remote: publish が返した「投稿先での番号」。消せたと確かめられないときは例外を出す
"""
