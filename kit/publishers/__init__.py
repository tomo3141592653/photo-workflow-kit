"""投稿先の部品。1つのファイルに publish と unpublish を書き、config.toml の publisher にファイル名を書く

publish(cfg, photo, make) -> 公開した場所（URL など）
    photo: {"id", "title", "taken"}   make(長い辺): 位置情報を落とした JPEG のバイト列
    失敗したら例外を出す（出さずに戻ると投稿済みになる）
    同じ id で2回呼ばれても、二重に投稿しない
unpublish(cfg, id)
"""
