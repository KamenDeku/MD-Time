"""Diccionario de fábrica del motor de nombres (se amplía con ``reglas.json``).

Una línea por nombre: ``canónico | alias que valen solos | alias que exigen contexto``.
Los alias van separados por ``;``. Mayúsculas, espacios y guiones no importan.
El nombre canónico vale solo, salvo que aparezca también en la tercera columna.
En ORIGINS la tercera columna son palabras corrientes: en un título solo cuentan si
van seguidas de OP/ED/OST o un número, entre corchetes o delante de " - ".
"""

# Contexto: en Kamen Rider el alias tiene que ir pegado a "Kamen Rider"/"KR".
RIDERS = """
Ichigo | | Ichigo;Ichigou;1号;1;一号
Nigo | | Nigo;Nigou;2号;二号
V3 | | V3
Riderman | Riderman;ライダーマン |
X | | X;エックス
Amazon | | Amazon;アマゾン
Stronger | | Stronger;ストロンガー
Skyrider | Skyrider;スカイライダー |
Super-1 | | Super-1;スーパー1;スーパーワン
ZX | | ZX
Black | | Black;ブラック
Black RX | | Black RX;RX;ブラックRX
Black Sun | | Black Sun;ブラックサン
Shin | | Shin;真
ZO | | ZO
J | | J
Kuuga | Kuuga;クウガ |
Agito | Agito;Agitō;Aguito;アギト |
Ryuki | Ryuki;Ryūki;龍騎 |
Dragon Knight | | Dragon Knight;ドラゴンナイト
Faiz | Faiz;ファイズ | 555;Phi's
Blade | | Blade;ブレイド;剣
Hibiki | | Hibiki;響鬼
Kabuto | | Kabuto;カブト
Den-O | Den-O;Denou;電王 |
Kiva | Kiva;キバ |
Decade | ディケイド | Decade
W | | W;Double;ダブル
OOO | オーズ | OOO;Ooo;OOOs
Fourze | Fourze;フォーゼ |
Wizard | ウィザード | Wizard
Gaim | Gaim;鎧武 |
Drive | | Drive;ドライブ
Ghost | | Ghost;ゴースト
Ex-Aid | Ex-Aid;Exaid;エグゼイド |
Amazons | | Amazons;アマゾンズ
Build | | Build;ビルド
Zi-O | Zi-O;ジオウ |
Zero-One | ゼロワン | Zero-One;01
Saber | セイバー;聖刃 | Saber
Revice | Revice;リバイス |
Geats | Geats;ギーツ |
Gotchard | Gotchard;ガッチャード |
Gavv | Gavv;ガヴ |
Zeztz | Zeztz;ゼッツ |
"""

SENTAI = """
Gorenger | Goranger;Himitsu Sentai Gorenger;ゴレンジャー |
JAKQ | J.A.K.Q.;ジャッカー電撃隊 | JAKQ
Battle Fever J | Battle Fever;バトルフィーバー |
Denziman | Denjiman;デンジマン |
Sun Vulcan | Sunvulcan;サンバルカン |
Goggle V | Goggle Five;ゴーグルファイブ;ゴーグルV |
Dynaman | ダイナマン |
Bioman | バイオマン |
Changeman | Dengeki Sentai Changeman;チェンジマン | Changeman
Flashman | Choushinsei Flashman;フラッシュマン | Flashman
Maskman | Hikari Sentai Maskman;マスクマン | Maskman
Liveman | Choujuu Sentai Liveman;ライブマン | Liveman
Turboranger | ターボレンジャー |
Fiveman | Chikyu Sentai Fiveman;ファイブマン | Fiveman
Jetman | ジェットマン |
Zyuranger | Jyuranger;ジュウレンジャー |
Dairanger | ダイレンジャー |
Kakuranger | カクレンジャー |
Ohranger | オーレンジャー |
Carranger | カーレンジャー |
Megaranger | メガレンジャー |
Gingaman | ギンガマン |
GoGoFive | Go Go V;ゴーゴーファイブ |
Timeranger | タイムレンジャー |
Gaoranger | ガオレンジャー |
Hurricaneger | Hurricanger;ハリケンジャー |
Abaranger | アバレンジャー |
Dekaranger | デカレンジャー |
Magiranger | マジレンジャー |
Boukenger | ボウケンジャー |
Gekiranger | ゲキレンジャー |
Go-Onger | Goonger;ゴーオンジャー |
Shinkenger | シンケンジャー |
Goseiger | ゴセイジャー |
Gokaiger | ゴーカイジャー |
Go-Busters | Gobusters;ゴーバスターズ |
Kyoryuger | Kyouryuger;キョウリュウジャー |
ToQger | Tokkyuger;トッキュウジャー |
Ninninger | ニンニンジャー |
Zyuohger | Jyuohger;Zyuoger;ジュウオウジャー |
Kyuranger | キュウレンジャー |
Lupin vs Patranger | Lupinranger;Patranger;Lupinranger vs Patranger;Lupinranger vs Patoranger;Lupin vs Pat ranger;LupinRanger VS PatrenRanger;ルパンレンジャー;パトレンジャー;ルパパト |
Ryusoulger | リュウソウジャー |
Kiramager | Kirameiger;キラメイジャー |
Zenkaiger | ゼンカイジャー |
Donbrothers | Don Brothers;Avataro Sentai Don Brothers;ドンブラザーズ |
King-Ohger | Kingohger;Ohsama Sentai King-Ohger;Sentia King Ohger;Sentai King Ohger;キングオージャー |
Boonboomger | Boomboomger;Bunbunger;ブンブンジャー |
Gozyuger | Gojuger;Gojyuger;ゴジュウジャー |
"""

# Contexto: el segundo grupo exige "hololive" (o un nombre completo); el tercero,
# además, ir solo en su tramo del título o en una etiqueta.
HOLOLIVE = """
Sora | Tokino Sora;ときのそら | Sora
Roboco | ロボ子さん;Robocosan | Roboco
Miko | Sakura Miko;さくらみこ | Miko
Suisei | Hoshimachi Suisei;星街すいせい | Suisei;すいせい
AZKi | | AZKi
Mel | Yozora Mel;夜空メル | Mel
Fubuki | Shirakami Fubuki;白上フブキ | Fubuki;フブキ
Matsuri | Natsuiro Matsuri;夏色まつり | Matsuri;まつり
Haato | Akai Haato;赤井はあと;Haachama;はあちゃま | Haato
Aki | Aki Rosenthal;アキ・ローゼンタール;アキロゼ | Aki
Aqua | Minato Aqua;湊あくあ | Aqua
Shion | Murasaki Shion;紫咲シオン | Shion
Ayame | Nakiri Ayame;百鬼あやめ | Ayame
Choco | Yuzuki Choco;癒月ちょこ | Choco
Subaru | Oozora Subaru;大空スバル | Subaru
Mio | Ookami Mio;大神ミオ | Mio
Okayu | Nekomata Okayu;猫又おかゆ | Okayu;おかゆ
Korone | Inugami Korone;戌神ころね | Korone;ころね
Pekora | Usada Pekora;兎田ぺこら | Pekora;ぺこら
Rushia | Uruha Rushia;潤羽るしあ | Rushia
Flare | Shiranui Flare;不知火フレア | Flare
Noel | Shirogane Noel;白銀ノエル | Noel
Marine | Houshou Marine;宝鐘マリン | Marine
Kanata | Amane Kanata;天音かなた | Kanata
Coco | Kiryu Coco;桐生ココ | Coco
Watame | Tsunomaki Watame;角巻わため | Watame;わため
Towa | Tokoyami Towa;常闇トワ | Towa
Luna | Himemori Luna;姫森ルーナ | Luna
Lamy | Yukihana Lamy;雪花ラミィ | Lamy
Nene | Momosuzu Nene;桃鈴ねね | Nene
Botan | Shishiro Botan;獅白ぼたん | Botan
Polka | Omaru Polka;尾丸ポルカ | Polka
La+ | La+ Darknesss;ラプラス・ダークネス | La+
Lui | Takane Lui;鷹嶺ルイ | Lui;ルイ
Koyori | Hakui Koyori;博衣こより | Koyori
Chloe | Sakamata Chloe;沙花叉クロヱ | Chloe
Iroha | Kazama Iroha;風真いろは | Iroha
Ao | Hiodoshi Ao;火威青 | Ao
Kanade | Otonose Kanade;音乃瀬奏 | Kanade
Ririka | Ichijou Ririka;一条莉々華 | Ririka
Raden | Juufuutei Raden;儒烏風亭らでん | Raden
Hajime | Todoroki Hajime;轟はじめ | Hajime
Riona | Isaki Riona;響咲リオナ | Riona
Niko | Koganei Niko;虎金妃笑虎 | Niko
Su | Mizumiya Su;水宮枢 | Su
Chihaya | Rindo Chihaya;輪堂千速 | Chihaya
Vivi | Kikirara Vivi;綺々羅々ヴィヴィ | Vivi
Calli | Mori Calliope;森カリオペ;Calliope | Calli
Kiara | Takanashi Kiara;小鳥遊キアラ | Kiara
Ina | Ninomae Ina'nis;一伊那尓栖;Ina'nis | Ina
Gura | Gawr Gura;がうる・ぐら | Gura
Ame | Watson Amelia;ワトソン・アメリア | Ame;Amelia
IRyS | | IRyS
Sana | Tsukumo Sana;九十九佐命 | Sana
Fauna | Ceres Fauna;セレス・ファウナ | Fauna
Kronii | Ouro Kronii;オーロ・クロニー | Kronii
Mumei | Nanashi Mumei;七詩ムメイ | Mumei
Baelz | Hakos Baelz;ハコス・ベールズ | Baelz;Bae
Shiori | Shiori Novella | Shiori
Bijou | Koseki Bijou;古石ビジュー | Bijou;Biboo
Nerissa | Nerissa Ravencroft | Nerissa
FUWAMOCO | Fuwawa;Mococo;Fuwawa Abyssgard;Mococo Abyssgard;フワモコ;フワワ;モココ;FUWAMOCO |
Elizabeth | Elizabeth Rose Bloodflame | Elizabeth;Liz
Gigi | Gigi Murin | Gigi
Cecilia | Cecilia Immergreen | Cecilia
Raora | Raora Panthera | Raora
Risu | Ayunda Risu | Risu
Moona | Moona Hoshinova | Moona
Iofi | Airani Iofifteen;Iofifteen | Iofi
Ollie | Kureiji Ollie | Ollie
Anya | Anya Melfissa | Anya
Reine | Pavolia Reine | Reine
Zeta | Vestia Zeta | Zeta
Kaela | Kaela Kovalskia | Kaela
Kobo | Kobo Kanaeru;こぼ・かなえる | Kobo;こぼ
"""

ORIGINS = """
FMA | Fullmetal Alchemist;Full Metal Alchemist;Hagaren;鋼の錬金術師;FMA |
MHA | My Hero Academia;Boku no Hero Academia;僕のヒーローアカデミア;ヒロアカ;MHA;BNHA |
Megaman | Mega Man;Rockman;ロックマン |
Sonic.exe | Sonic exe |
Sonic | Sonic the Hedgehog;ソニック;Sonic |
Symphogear | Senki Zesshou Symphogear;シンフォギア |
INDIE CROSS | |
Touhou | Touhou Project;東方Project;東方アレンジ;東方ボーカル |
Vocaloid | ボーカロイド;ボカロ;初音ミク;Hatsune Miku |
Dandadan | ダンダダン |
FNF | Friday Night Funkin;Friday Night Funkin' |
Naruto | Naruto Shippuden;ナルト |
Boruto | |
Evangelion | Neon Genesis Evangelion;エヴァンゲリオン |
Overlord | オーバーロード | Overlord
Gurren Lagann | Tengen Toppa Gurren Lagann;グレンラガン |
Soul Eater | ソウルイーター |
Mashle | マッシュル |
Durarara | デュラララ |
Platinum End | プラチナエンド |
Tales of Zestiria | Zestiria;テイルズ オブ ゼスティリア |
DanMachi | ダンまち;Is It Wrong to Try to Pick Up Girls in a Dungeon |
Accel World | アクセル・ワールド |
TMNT | Teenage Mutant Ninja Turtles;Ninja Turtles;ミュータント タートルズ |
Danny Phantom | ダニー・ファントム |
Treasure Planet | El planeta del tesoro;トレジャー・プラネット |
Undertale | アンダーテール |
Deltarune | デルタルーン |
Hollow Knight | Silksong;ホロウナイト |
ULTRAKILL | ウルトラキル |
Persona | | Persona;ペルソナ
One Piece | ワンピース | One Piece
Bleach | BLEACH 千年血戦篇 | Bleach;ブリーチ
Dragon Ball | ドラゴンボール |
Demon Slayer | Kimetsu no Yaiba;鬼滅の刃 |
Chainsaw Man | チェンソーマン |
Attack on Titan | Shingeki no Kyojin;進撃の巨人 |
Digimon | デジモン |
Pokemon | Pokémon;ポケモン;ポケットモンスター |
Yu-Gi-Oh | 遊戯王;遊☆戯☆王 |
Transformers | トランスフォーマー |
Ultraman | ウルトラマン |
Gundam | ガンダム |
Garo | 牙狼 | Garo
RWBY | |
Genshin Impact | Genshin;原神 |
Guilty Gear | ギルティギア |
Final Fantasy | ファイナルファンタジー |
Kingdom Hearts | キングダムハーツ |
Jujutsu Kaisen | 呪術廻戦 |
Spy x Family | スパイファミリー |
Oshi no Ko | 推しの子 |
Frieren | Sousou no Frieren;葬送のフリーレン |
Bocchi the Rock | ぼっち・ざ・ろっく |
K-On | けいおん | K-On
Love Live | ラブライブ |
Idolmaster | iDOLM@STER;アイドルマスター |
BanG Dream | バンドリ |
Project Sekai | プロセカ;プロジェクトセカイ |
Sword Art Online | ソードアート・オンライン | SAO
Re Zero | Re:Zero;リゼロ |
Fairy Tail | フェアリーテイル |
Black Clover | ブラッククローバー |
Hunter x Hunter | HxH;ハンターハンター |
JoJo | JoJo's Bizarre Adventure;ジョジョの奇妙な冒険 | JoJo;ジョジョ
Tokyo Ghoul | 東京喰種 |
Death Note | デスノート |
Code Geass | コードギアス |
Madoka Magica | まどか☆マギカ;まどマギ |
Steins;Gate | シュタインズ・ゲート |
Fate | Fate Stay Night;Fate Grand Order;Fate Zero;Fate Apocrypha | Fate
Sailor Moon | セーラームーン |
Cowboy Bebop | カウボーイビバップ |
Inuyasha | 犬夜叉 |
Yu Yu Hakusho | 幽遊白書 |
One Punch Man | ワンパンマン |
Mob Psycho 100 | モブサイコ |
Tokyo Revengers | 東京リベンジャーズ |
Haikyuu | ハイキュー |
Fire Force | Enen no Shouboutai;炎炎ノ消防隊 |
Blue Exorcist | Ao no Exorcist;青の祓魔師 |
Noragami | ノラガミ |
Akame ga Kill | アカメが斬る |
Dr. Stone | ドクターストーン |
Solo Leveling | 俺だけレベルアップな件 |
Kaiju No. 8 | 怪獣8号 |
Vinland Saga | ヴィンランド・サガ |
Made in Abyss | メイドインアビス |
Cyberpunk Edgerunners | Edgerunners |
Helluva Boss | |
Hazbin Hotel | |
The Amazing Digital Circus | Amazing Digital Circus |
FNAF | Five Nights at Freddy's |
Cuphead | |
Minecraft | |
Zelda | The Legend of Zelda;ゼルダの伝説 |
Mario | Super Mario;スーパーマリオ | Mario
Kirby | 星のカービィ | Kirby
Metroid | メトロイド |
Castlevania | 悪魔城ドラキュラ |
Devil May Cry | デビルメイクライ |
NieR | NieR Automata;ニーア オートマタ | NieR
Xenoblade | ゼノブレイド |
Fire Emblem | ファイアーエムブレム |
Honkai Star Rail | 崩壊スターレイル |
Honkai Impact | 崩壊3rd |
Zenless Zone Zero | ゼンレスゾーンゼロ |
Wuthering Waves | 鳴潮 |
Arknights | アークナイツ |
Blue Archive | ブルーアーカイブ;ブルアカ |
Umamusume | Uma Musume;ウマ娘 |
League of Legends | |
Valorant | |
Elden Ring | |
Dark Souls | |
Monster Hunter | モンスターハンター |
Street Fighter | ストリートファイター |
Tekken | 鉄拳 |
BlazBlue | ブレイブルー |
Metal Gear | メタルギア |
Arcane | | Arcane
Doom | | Doom
Celeste | | Celeste
Omori | |
"""


def parse(block: str) -> list[tuple[str, list[str], list[str]]]:
    entries = []
    for line in block.strip().splitlines():
        name, strong, weak = (part.strip() for part in line.split("|"))
        strong_list = [a for a in strong.split(";") if a]
        weak_list = [a for a in weak.split(";") if a]
        if name not in weak_list:
            strong_list.insert(0, name)
        entries.append((name, strong_list, weak_list))
    return entries
