"""The visuals that ready shows choose from, by what they look like.

Each one is a visual of the collection: its key, and its name for people. All of them were watched for
half a minute: they keep their colors, never flash more than twice in a second, show no people, and are
quick to draw. ``tests/test_shows.py`` checks that again if the collection is there. If a device has none
of the visuals of a family, a setlist takes the best ones that there are.
"""

GOLD = (       # gold lines and sparks on black
    ("b7f564cd870d86ecb191108d", "projectK - Neo Soul - Espirografo Tibio"),
    ("d4810a798202763a64fdf158", "projectK - Boom Bap - Bucle de Noventa"),
    ("b69bc287ab99766c98a7f439", "EoS - pointfield 06 changing arcform"),
    ("9edbe6e0deea61f442c1c35b", "MilkDrop2077.21989"),
    ("b043d769a789ba7c940ecd40", "G balls 2 newfella sandman212 fire2"),
    ("52e4bbde73ead77ff376ef69", "Tripgnosis - Golden"),
)

CHAMPAGNE = (       # pale gold, quiet
    ("b69bc287ab99766c98a7f439", "EoS - pointfield 06 changing arcform"),
    ("9edbe6e0deea61f442c1c35b", "MilkDrop2077.21989"),
    ("cc7ac858062de68f1d95c43c", "suksma - truth, rarity --- Isosceles edit01"),
    ("641618720cd35a6e78f5661c", "suksma - truth, rarity --- Isosceles edit01 - NoWavesNoShapes"),
)

VEINS = (       # gold that fills everything, for letters and shapes
    ("f8f304ab24893b44f028960f", "s05682_w2140_c2725"),
    ("9c67d11804684ce5775511b8", "G balls 2 newfella sandman212 fire4"),
    ("20945d4fef32c20c76070175", "KURT_HDS_15"),
    ("45b735a5832da03aaf9ba604", "Beatdrop2077.025 Pattern 3d2"),
    ("6e62f5fbeb3dacd36d4b551e", "md1 ps effects experiment 2.0 - warp prototype 2 + rot -fixed"),
    ("b49aa6a78429f7eb754ca6cb", "ARemake an Recreate in HDFX - Amandio C - Small life ft AdamFX n Rovastar - Thru the InfectionFX"),
)

CANDLE = (       # slow and warm
    ("5d55dd800825c6b1bfacefda", "oldskool"),
    ("460abcd8b5b39853e7d75d36", "3D - shockwaves"),
    ("3c9181124941deb8d219f857", "MilkDrop2077.15678"),
    ("1d4d47cfd89241f5f44282c3", "suksma - truth, rarity --- Isosceles edit05"),
    ("a2024e4ace7960afbeec71f4", "projectK - Thrash Metal - Velocidad Letal"),
    ("a4b346c365263172488d0e87", "projectK - Rock - Espirografo Ardiente"),
)

ROSE = (       # soft pink
    ("f59abeb093a9ba8aca41427e", "MilkDrop2077.23432"),
    ("8b77e860026f7335b5b9dc59", "suksma - truth, rarity --- Isosceles edit02"),
    ("e69567d6b0211b955ec3d2e3", "projectK - RnB - Seda Deslizante"),
    ("4ec1f2200c0c879cd4bd499d", "projectK - Phonk - Espirografo Sucio"),
    ("99e12ea3aee5f026244696e0", "projectK - Jazz Fusion - Tunel Asimetrico"),
)

PINK = (       # magenta light
    ("d667bc3fb51f92d2476519d2", "Beatdrop2077.022 Simple Wave 6f2"),
    ("8755101fc489f712c03d3a7e", "projectK - Funk - Espirografo Elastico"),
    ("3ade7dee863ef925a15b1f24", "EoS+Phat - Flare"),
    ("8b77e860026f7335b5b9dc59", "suksma - truth, rarity --- Isosceles edit02"),
    ("e69567d6b0211b955ec3d2e3", "projectK - RnB - Seda Deslizante"),
    ("4ec1f2200c0c879cd4bd499d", "projectK - Phonk - Espirografo Sucio"),
)

WARM = (       # orange and red evening light
    ("e4b3ce4fd3b3ee75018d6740", "Starman & Geiss - Reactor Core"),
    ("c70abf19f33a59196b3c6904", "projectK - Ranchera - Espirografo Dorado"),
    ("eacada00edb0d37b5415a441", "EoS + Phat - chasers 13 sentinel 616_Pretty_interesting"),
    ("84eec093a3a8834d5efaba9c", "Eo.S. - spark C_Phat_Jester_Mix_v2 (xbmc speed tweak)"),
    ("a2024e4ace7960afbeec71f4", "projectK - Thrash Metal - Velocidad Letal"),
    ("a4b346c365263172488d0e87", "projectK - Rock - Espirografo Ardiente"),
)

FIRE = (       # flames and embers
    ("ca2a78ca255476d3f50bdc34", "Jian Simanjuntak - Painting On Antidote (Fire Explosion Mix)"),
    ("f7d938769cd748ab70a691cf", "Aderrasi - Burning Form (Seething Mass)_1"),
    ("ba962f08f5d92ae72c73d425", "projectK - Huapango - Falsete Quebrado"),
    ("84399362e05af30571c694b2", "projectK - Thrash Metal - Espirografo Rabioso"),
    ("45c1e65552c40da242bff09d", "MilkDrop2077.11568"),
)

RED = (       # red light on black
    ("69dd4345679c84b38f0b11e7", "Eo.S.+Phat - Flare_suck_v2"),
    ("04beafff24f309b981d7955c", "projectK - Rockabilly - Espirografo Saltarin"),
    ("fce1f0e8097cf21c00fb364d", "Pithlit - Whirlpool"),
    ("dc7f19d2140c7ad780f1bf43", "EVET - spark C_Stained Glass Fires"),
    ("8d9bb26db8c272580e9d50be", "Isosceles Mashup 20240608 v060"),
    ("346c7df9ae5ad37705f27734", "s01545_w0941_c2960"),
)

FIESTA = (       # suns and flowers in warm colors
    ("3d81c6eda91e225167c63f83", "amandio c - helios 3"),
    ("09227a357dc559783d3beb9e", "amandio c - helios 2"),
    ("dc7d05f1db837e9da14174d9", "projectK - Guaracha - Mandala Percutido"),
    ("c70abf19f33a59196b3c6904", "projectK - Ranchera - Espirografo Dorado"),
    ("84eec093a3a8834d5efaba9c", "Eo.S. - spark C_Phat_Jester_Mix_v2 (xbmc speed tweak)"),
    ("1493f850e8074c56b734df7f", "projectK - Vallenato - Oleaje Diatonico"),
)

PARTY = (       # all colors on black
    ("6d35488cf451fa3529daa400", "Jian Simanjuntak - Glowing Flower Abstract - Rainbow Mix"),
    ("6544bf5098e1b704f8d9ea3e", "suksma - diploautomatic autoimmunity vs passivematic aggpressive"),
    ("3cbc6841d1fd5e1ae6337bf6", "Zylot - Fusion (Spinners mix) (March 2018)"),
    ("2bd4123e89ba8b3a9a51b2fa", "Timmy-HypermuzicColour(Cos&Tan"),
    ("071b7485517be9722cfee7e5", "From Adam FX 2 phat + Eo.S. - Bass_responce_Red_Movements_Disorienting nebula2 + Pieturp"),
)

RAINBOW = (       # all colors everywhere
    ("20b253d780eb202a94e6f140", "bdrv + al - 3'C psycowpat"),
    ("f3e3f444684e9a1319a1a2b5", "BrainStain [Remix Tie Dye] Geiss - Skin Dots Multi-layer 3"),
    ("fc26e85b5a9f2fdef02cff80", "BrainStain [Remix Dig Camo] Geiss - Skin Dots Multi-layer 3"),
    ("cb0c57429d2b588f74fddc24", "BDRV Aderrasi - Airhandler (Air of Paradise - Navigator) BDRV et AL rmx2"),
    ("4b97690347ed7978ece2f84a", "va ultramix2 - 430"),
    ("649f8340d658d861ee903696", "beta106i - Airhandler (Last Breath - Calm Features) - NoWavesNoShapes"),
    ("7ef57d119b2096ced5d0b9ac", "Phat_Zylot_EoS Trippy_rotation_v2_squares - NoWavesNoShapes"),
)

VIOLET = (       # violet and blue
    ("0d4ac1d2ea0d5722d0f07551", "projectK - City Pop - Espirografo de Seda"),
    ("97099f0a95ea50da25c46fd7", "projectK - Blues - Espirografo Lento"),
    ("cbedd2d9ba60114c14594498", "AcidScope - Hypno Spiral"),
    ("fd8eb4ce800e20070ee48824", "projectK - K-Pop - Facetas Radiales"),
    ("98090d35b8f49a10e7e3cd78", "projectK - Italo Disco - Arpegio en Espiral"),
    ("bd205fff0723a2e80dd03214", "MilkDrop2077.27715"),
)

BLUE = (       # deep blue
    ("cac61512c580b5258d04f157", "Rovastar and Zylot - Sea Of Zigrot"),
    ("7fcc4886402ab1af69778ff2", "Stahlregen - Do the Wave (V2)"),
    ("9dee6364c4c0f0420a727948", "projectK - Power Metal - Galope Infinito"),
    ("631cf392dc91d2027b363583", "projectK - Blues - Lamento en Espiral"),
    ("617c18876f8e6f47b76b8ba5", "Mig_304 - NoWavesNoShapes"),
    ("1895de8be1f2593b6c3f83a1", "Rovastar&zylot-seaofzigrot"),
)

ICE = (       # white and light blue
    ("13ffc139e49f9db2b04cda1a", "projectK - New Age - Espirografo Sereno"),
    ("2548e43c8fab152dea6bc46a", "AcidScope - Electric Helix"),
    ("92ed329568ed8454e5ee2d1b", "Jian Simanjuntak - Black Hole (Cyan Mix)"),
    ("235e98f9761044d44fd38eb7", "projectK - Post-Rock - Espirografo Paciente"),
    ("8fcba9907ed7e2ed0d047099", "TonyMilkdrop - The Joy Of Deep-sea Starfish"),
    ("9012283e81558a2046076c9e", "MilkDrop2077.13976"),
)

GREEN = (       # green light
    ("ac61fb2357bc7502e27cab60", "Stahlregen - Oldschool Aether Wave"),
    ("48453b3ba47e141e11bfbf11", "projectK - Celtica - Espirografo de Plata"),
    ("9ddd3c2195730a1d86119925", "projectK - Corridos Tumbados - Haz Torcido"),
    ("ee04c5424c78adbafdc1fa72", "projectK - Guaracha - Espirografo Verde"),
    ("ac14f043272a3d4bff0a0850", "Stahlregen + Esotic + Idiot24-7 + Rozzer + Zylot - Digital Heartbeat"),
)

AURORA = (       # curtains of light
    ("9ddd3c2195730a1d86119925", "projectK - Corridos Tumbados - Haz Torcido"),
    ("7fcc4886402ab1af69778ff2", "Stahlregen - Do the Wave (V2)"),
    ("cac61512c580b5258d04f157", "Rovastar and Zylot - Sea Of Zigrot"),
    ("92ed329568ed8454e5ee2d1b", "Jian Simanjuntak - Black Hole (Cyan Mix)"),
    ("ac61fb2357bc7502e27cab60", "Stahlregen - Oldschool Aether Wave"),
)

STARS = (       # small lights on black
    ("4e903b80770395f40c9a9fad", "fiShbRaiN_Phat_snowflake"),
    ("f49d2f4e2b570c60ba332fa3", "MilkDrop2077.22687"),
    ("8d9bb26db8c272580e9d50be", "Isosceles Mashup 20240608 v060"),
)

BURSTS = (       # light that flies apart
    ("e3497076456ba58431bbc5a4", "Isosceles Mashup 20200824 v009"),
    ("bd53b0c31b1e1bcca9515a1e", "_Eo.S. + Phat - cubetrace - v4"),
    ("394a7a22baa8073c5b84a66a", "MilkDrop2077.25430"),
    ("6204a1867d8430c1984af5a5", "ORB - Nova Sunrise"),
    ("690310ba90f20859bf70f0fd", "Royal - Mashup (161)"),
    ("50dd5f1b9504387fd4712de0", "Stahlregen & Aderrasi + Geiss + Rovastar - Filled Dahlia (MashUp 31b)"),
)

ENERGY = (       # rays and hard edges
    ("e3497076456ba58431bbc5a4", "Isosceles Mashup 20200824 v009"),
    ("6e85df245d9fd288834b2bb4", "qqqcccllluubbeerrss0000000000000000"),
    ("623915ae388651436842a52f", "ORB + Mstress + AdamFX - Planetary Alignment Acid Burn - Gravitational"),
    ("8fcba9907ed7e2ed0d047099", "TonyMilkdrop - The Joy Of Deep-sea Starfish"),
    ("192984fc2b0831c12c5cda33", "shifter - ice ripples BDRV et AL rmx"),
)

MONO = (       # patterns that work in black and white
    ("94a31f01a158d3fea2c5403f", "amandio c, flexi, martin - Op illusions - curved4"),
    ("c55433e99418f6851953adf3", "Krash&StudioMusic-Spider'sHeave"),
    ("7751fb75f913de9d3372a31d", "amandio c, flexi, martin - Planet escher - pyramid1"),
    ("fff66affc823175e2f84d35f", "amandio c - secret garden 7"),
    ("fd2cec462bc8ea2502311df3", "amandio c, flexi, martin - Op illusions - curved1"),
    ("ebbb83d7b18e638cc72fe83f", "va ultramix - 195"),
)

SMOKE = (       # smoke and slow shadows
    ("c365f67fbd8f8e38b9dc78b7", "MilkDrop2077.2825"),
    ("3c9181124941deb8d219f857", "MilkDrop2077.15678"),
    ("460abcd8b5b39853e7d75d36", "3D - shockwaves"),
    ("92ed329568ed8454e5ee2d1b", "Jian Simanjuntak - Black Hole (Cyan Mix)"),
    ("af69288728895fb407506a36", "spacedust"),
)

DEEP = (       # water at night, very slow
    ("cac61512c580b5258d04f157", "Rovastar and Zylot - Sea Of Zigrot"),
    ("7fcc4886402ab1af69778ff2", "Stahlregen - Do the Wave (V2)"),
    ("360d1be19868f79e566c1b92", "Stahlregen - Pulse"),
    ("1895de8be1f2593b6c3f83a1", "Rovastar&zylot-seaofzigrot"),
    ("92ed329568ed8454e5ee2d1b", "Jian Simanjuntak - Black Hole (Cyan Mix)"),
)
