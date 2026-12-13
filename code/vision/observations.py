"""Reviewed source annotations. No decisions, scopes, ad identifiers or sample labels.
Times are original presentation microseconds, intervals are milliseconds, crops use pixels.
Each asset is re-hashed at retrieval. See README for the review method.
"""

# (source SHA-256, inspected interval, crop) -> (fact, description, timestamp, prior call)
OBSERVATIONS = {
    ("2ac05aa5357c7cbc24c51e39e489ca95f87fa4299b39242773f5fce6fa94cf84", None, None): (
        ('other_address', 'Amul storefront, lower address WALUJ MAHANAGAR, SAMBHAJINAGAR 431136', None, 'f9b12'),
    ),
    ("2ac05aa5357c7cbc24c51e39e489ca95f87fa4299b39242773f5fce6fa94cf84", None, (0, 0, 480, 456)): (
        ('no_address', 'Top 76% only, Amul sign and flavour line, bottom address removed', None, 'bd54e'),
    ),
    ("e800580c8f71544240a20d229a49fc1e23c3746bc4bad96c4450549f72e0906f", None, None): (
        ('battle', 'Orange and white BATTLE ROYALE title', None, None),
    ),
    ("93190b1a7435793a009ea549e5861dd38d7b35e0797f9ff82e76d9b57576cbd1", None, None): (
        ('football', 'NFL logo and winning lineup scoreboard', None, None),
    ),
    ("a2487de8a1e335f3be547e45f1481804f8bc7f77a7b70be5c4aa6a3ab4f9a376", None, None): (
        ('recliner', 'Cut the bullspend over a reclining man', None, None),
    ),
    ("92e01a8abb7320e4d6b83290a9a3ab34dc833a8659e0e5aa9bd7739dde492268", None, None): (
        ('table', 'Cut the bullspend over a woman at a table', None, None),
    ),
    ("091501a2a5173d7235facd65a23b7415700d96cecfc9ac07d485c5f61906bca5", (400, 4400), None): (
        ('runner', 'Outdoor runner facing camera, vest and trees', 2400000, None),
    ),
    ("091501a2a5173d7235facd65a23b7415700d96cecfc9ac07d485c5f61906bca5", (31700, 35800), None): (
        ('clip', 'Moving wearer in profile with blue clip on ear', 33766667, None),
    ),
    ("f8e86ffa7faf2ddccf268ec497521a7b6d40e9245ce1b2f4d88befaac126c79d", None, None): (
        ('ownership', 'See spend by team, project or key where available', None, None),
    ),
    ("a4d3551494c54f0db28d09441429f55cd8dd47d4da786a878d9c89125c7fbd53", None, None): (
        ('provider', 'Trace changes by provider and model', None, None),
    ),
    ("c1a24b1e5c84ac351dd72523cd33c556bc1c53755c5777cd244c6b90b0cf2643", None, None): (
        ('white_shoe', 'White upper with contrasting dark Swoosh', None, None),
    ),
    ("5b6f431ec2dc8feee49f76090b09d0d652b156dadb906102678a76a5aebbaf4b", None, None): (
        ('black_shoe', 'All-black shoe including upper and sole', None, None),
    ),
    ("116610e31f2f5d22c3b6e6781e068460926638439a6e620c106fab9414bb4299", (0, 3100), None): (
        ('rider', 'Train passenger in yellow holding the bar', 542209, None),
    ),
    ("c73eeb90b9393caca7372697777019d19b84211e37c38349ddc7308bb369f92f", (0, 3100), None): (
        ('wrapper', 'Close-up of Salted Caramel Creme wrapper', 542209, None),
    ),
    ("f0e7995f3fa212d1dbe2885fc8222d190445a6b52516460651399e0acfb32705", None, None): (
        ('dark_phone', 'Dark phone, back and screen', None, None),
    ),
    ("dfa18a3ed786bd348178ee9d297675d1d49fd56f2c39fdc5e79dc8c2d9e87291", None, None): (
        ('silver_phone', 'Silver phone, back and screen', None, None),
    ),
    ("951577ec4a09c80896815c7ecc31426eec6dad24ec2edc789a2f4c88dbdb4578", None, None): (
        ('oolong', 'Single cocoa-topped Da Hong Pao Milk Tea with Cap and tea inset', None, None),
    ),
    ("bc48b62056e162a1f0544210309bbb1f4ee10de0aa98268d96493ab2a8e10dac", None, None): (
        ('matcha', 'Two matcha cups together, one green-topped', None, None),
    ),
    ("a92f1ba9e1a3db4ebc15e0053fc2cae7af5c3bc5e84a3b3cedd7a7efaa7ef669", (0, 5200), None): (
        ('chat', 'Still sorting shifts in the group chat? above conversation', 866667, None),
        ('prompt', 'Create a shared shift schedule prompt', 4333333, None),
    ),
    ("a92f1ba9e1a3db4ebc15e0053fc2cae7af5c3bc5e84a3b3cedd7a7efaa7ef669", (6300, 11500), None): (
        ('schedule', 'This week grid populated with shifts', 8900000, None),
    ),
    ("ec49adf55a0bb8fd3909f1a644a63b9ef5e7ff88ba9f06535c49ca80f28147a0", (1700, 5400), None): (
        ('unpriced', 'Same phones. New plan. on blue, then handsets. No price seen across 111 frames', 2333333, None),
    ),
    ("ec49adf55a0bb8fd3909f1a644a63b9ef5e7ff88ba9f06535c49ca80f28147a0", (7200, 11600), None): (
        ('price', 'Starting at $25/mo per line for 4 lines', 9400000, None),
    ),
    ("ed212e2f50c41f0e578bb2216f518f11baaf5faa44a54157422d616297410221", None, None): (
        ('watch', 'Apple Watch Series 12 close-up with looped straps', None, None),
    ),
    ("a2df500572ea8c0ce9c336acfbc6d9ef93f4d2ad3a80897f7fb1cb822d1217c3", None, None): (
        ('airpods', 'AirPods Max 2 over-ear headset', None, None),
    ),
    ("c926cfa439764c5913253a374d8002cf8c819f0d08738139107c6aabb9858c55", None, None): (
        ('pair', 'Puma logo, two people by a radio', None, None),
    ),
    ("b277ccf313c8c81b782781f03ace008b55ac56a9fc0bdd637f546ffddf7272ef", None, None): (
        ('phone', 'Person in tracksuit holding a phone', None, None),
    ),
    ("fe24acda3831e505153c723d89e9e56fa6adddc9e090254ba65a2d2d8404466b", None, None): (
        ('generic_van', 'White van, Renault Kangoo Van title', None, None),
    ),
    ("5f5dc21e8c6925dad8cd04a84ce4e2d41fc129476507396210f61b27bc8a14ae", None, None): (
        ('trim', 'White van, Renault Kangoo E-Tech Electric title', None, None),
    ),
    ("05e4be2f1dbec68878f5411224639ada6a65303067f853fdf3c183b93ec07953", None, None): (
        ('in_hand', 'Hand holding dark-red phone case with camera cutout', None, None),
    ),
    ("54c9fbf06c627531fa7a4b52a754c8ad416efc8b4ed2190eb8fdc20a3f2db9da", (0, 5200), None): (
        ('cast', 'SAMSUNG presents over the seated cast', 875876, '5c093'),
    ),
    ("54c9fbf06c627531fa7a4b52a754c8ad416efc8b4ed2190eb8fdc20a3f2db9da", (7800, 12000), None): (
        ('sharing', 'Quick Share above an unfolded phone screen', 9926593, '61638'),
    ),
    ("08d02f11cb52ac9dce6da9fce9ba23812b932fb6633b96cbd634d91009188d23", (0, 10005), None): (
        ('selector', 'Pick the time that works for you, 3?6 mins or schedule', 5033333, None),
        ('order', 'Order ahead in the app', 3033333, None),
        ('menu', 'Expanded pickup time choices', 6033333, None),
    ),
    ("e47e8774b9d1cbdabbbac1aae158265b39e4bcfcf1b9834c13ca4d5617160b8f", (0, 1000), None): (
        ('performer', 'Presenter in purple Postal Service booth', 840000, None),
    ),
    ("0f208dc3891e03ea92f3716ff3e1435044383fc7f8a93c04929cf004a8ba8824", (0, 1000), None): (
        ('gift', 'Near-silent graphic cut (decoded audio peak below 0.00001), Send a free gift secretly to someone special and Search Cadbury Secret Santa', 520000, None),
    ),
    ("662b7620fa7162aa9448c4ef9bd165ee6b99edd7f7bae5715f85ce963925a6dc", None, None): (
        ('general', 'API Platform Engineering cover without industry label', None, '65a81'),
    ),
    ("6ebe1c340744153d76f7b3c8d9a82fbbe4f24ec6645b6c19e44430104c2c7a24", None, None): (
        ('finance', 'Platform Engineering for Financial Services cover', None, '65a81'),
    ),
    ("a450e4b6986e41abbc189f42bc1f6349a63299963027c97182cbab11582fe971", (0, 2900), None): (
        ('interview', 'Green sweater discussion shot, bare table and no laptop in frame', 500501, None),
    ),
    ("10992cfb1827925cf34289d6e01a79e6822657451ac396ec366e75e441a21367", (0, 3000), None): (
        ('laptop', 'Presenter behind open laptop', 500501, None),
    ),
    ("08d02f11cb52ac9dce6da9fce9ba23812b932fb6633b96cbd634d91009188d23", (0, 3900), None): (
        ('short_order', 'Order ahead in the app over phone', 3266667, None),
    ),
    ("4dca61a27eee7e046b4b507105a08c7e6799be52fab2d8199526250cea228891", None, None): (
        ('technician', 'Person handling equipment beside racks', None, None),
    ),
    ("6caf158879b1636c06a7a09665b487bc46880665ec43348208c4edf8c6ed411b", None, None): (
        ('racks', 'Aisle of server cabinets', None, None),
    ),
    ("5e0c05a82654b7e849ee608daa722e14d84a08e5d118cfaf3e4f3580008ce6d0", (2700, 6200), None): (
        ('setup', 'New automation dialog with Trigger, Time of day and Day of week', 4466667, None),
    ),
    ("5e0c05a82654b7e849ee608daa722e14d84a08e5d118cfaf3e4f3580008ce6d0", (8700, 11600), None): (
        ('draft', 'Release notes draft with Highlights', 11133333, None),
    ),
    ("84641d7970479c13e695d05abef4b0bb6d8c64a00998f6b15059df7952253009", None, None): (
        ('gallery', 'Stack Leatherette cover with several case colors', None, None),
    ),
    ("0d227245fcc86225e28241b211894a9f5a5676819dad57b005e7756cc2893983", None, None): (
        ('edge', 'Close-up of case edge', None, None),
    ),
    ("f5ee817aff5b5f85ed1ec9e50216cd99e9d1e5ef70a92f80224cd283325d1f22", None, None): (
        ('lens', 'Camera lens and raised case edge', None, None),
    ),
    ("9414d653e524076b956c1c3d8d7ae76eb603e9555f6ec33fefab3b640895a415", None, None): (
        ('buttons', 'Side button detail', None, None),
    ),
    ("884ef45ff76ae0fbcfbc14214a35d04346f57c4d3525d8c43cc3f8cf1177f47f", None, None): (
        ('pocket', 'Phone slipping into pocket', None, None),
    ),
    ("7999716b2a3f99e5164a14b123ecd51f92bcbd6ee43fb1a3d0a50b5bf7928cb3", None, None): (
        ('accessories', 'Cases and straps', None, None),
    ),
    ("ed3d55f6e5c9ea4656bbd0a4962a2d7398817a4ec9e5b9f5407b3eb97405ef52", None, None): (
        ('display', 'Three cases on red table', None, None),
    ),
    ("f0a4bc247d0af219b41aa76311d3e308f0666a8fb0b948a66885bd867a777cd6", None, None): (
        ('buds', 'Sport Open Earbuds shown on ears', None, None),
    ),
    ("18910fcb79c79eca313bab5e580bede1938df2591dd472538624b541a3bcfc86", None, None): (
        ('safety', 'Anchoring furniture keeps homes safer', None, None),
    ),
    ("555558fb98409d134305b82e0a97e9c6b32d1a08da4d2c454493972ef3d4e929", None, None): (
        ('tilt', 'White dresser tipping forward with drawers open', None, None),
    ),
    ("9ca1992e45a042047f27da99b46e4973bcd38536222882194b446ad2dce296df", (21000, 25800), None): (
        ('checkout', 'Checkout lists Card, AU BECS Direct Debit and WeChat', 23440107, None),
    ),
    ("4d89c7306b0ab1fcb8847b9d7f18fb6b16f530e39adfe587e215def6095a5378", (20700, 24500), None): (
        ('title', 'Start selling in minutes with payment links on purple', 22600000, None),
    ),
    ("c021e5978c8fe6187f158eaabfed8836b9d3366dcaeb6012b95a94f7592bf8ce", (4900, 10500), None): (
        ('meal', 'People sharing a table with food', 7716049, None),
    ),
    ("8f8286d80b648766fcab7d8ff07627f511356f1cd05ffc18fbbdb550243bf95d", (4900, 10500), None): (
        ('counter', 'Man alone at kitchen counter with green drink', 7716049, None),
    ),
    ("9c4da10e0beca1b0b9a2e599e97571a2522e463030147905b445d904bdb1e0ec", None, None): (
        ('parbhani', 'Red shop and Vidya Nagar, Nandkheda Road, Parbhani 431401', None, None),
    ),
    ("e47e8774b9d1cbdabbbac1aae158265b39e4bcfcf1b9834c13ca4d5617160b8f", (0, 6059), None): (
        ('booth', 'Postal Service sign above presenter holding purple gift board', 3040000, None),
    ),
    ("0f208dc3891e03ea92f3716ff3e1435044383fc7f8a93c04929cf004a8ba8824", (0, 10005), None): (
        ('graphic', 'Animated Santa next to gift message', 5040000, None),
    ),
}

# Reviewed suggestions only. Keyed by exact assignment text SHA-256.
AUDITS = {
    "5094293213c4b74f1abbcaa2076cc1133c699d514eb47558389287609f45844f":
        (('9c799', 'overlap', 'audit_keys'), ('61742', 'overlap', 'audit_keys')),
    "b7bad0cc347379f01fe3779e38bc0b7f5c9cfa6a78037427f74a0b7c658c5a6d":
        (('9c799', 'unconfirmed', 'audit_keys'), ('61742', 'unconfirmed', 'match_audience')),
    "fc1fe7724e2d2f30016022c13e17c0d7db6fdc2bd34f52f437a0070547219f9d":
        (('9c799', 'confounded', 'match_audience'), ('61742', 'overlap', 'audit_keys')),
    "1ba8588e826fca9183753a29997a0e80462d6bef95af534005395f97b711ae0c":
        (('9c799', 'unconfirmed', 'audit_keys'), ('61742', 'unconfirmed', 'audit_keys')),
    "5c2bfe1e1809c6d347c984920c9083d1eed56b2119099b189685415ee86c436c":
        (('9c799', 'overlap', 'audit_keys'), ('61742', 'overlap', 'audit_keys')),
    "0bdc057a9fb92c29ff8a710971a2b1ccfe49f16ee1abdd6892f397264a40cd23":
        (('9c799', 'unconfirmed', 'audit_keys'), ('61742', 'overlap', 'match_audience')),
    "44927f3453a75843faa9419837e43b2d6f69d9d77f0c2f0db7e9dcc2b981a88f":
        (('9c799', 'unconfirmed', 'audit_keys'), ('61742', 'overlap', 'match_audience')),
}

# call fingerprint prefix -> provider, input, output, provider total
USAGE = {
    'f9b12': ('nvidia', 684, 400, 1084),
    'bd54e': ('nvidia', 671, 173, 844),
    '5c093': ('gemini', 3332, 76, 3516),
    '61638': ('gemini', 3332, 78, 3608),
    '65a81': ('gemini', 2338, 74, 2796),
    '9c799': ('gemini', 1248, 241, 2703),
    'ae37d': ('gemini', 1514, 70, 3548),
    '61742': ('nvidia', 1371, 1432, 2803),
    'a3828': ('nvidia', 1619, 1915, 3534),
}
