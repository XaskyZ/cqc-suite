"""Season 1 rosters (19.11.2026): Discord roster of the CQC server + verified stars from the org bot.
League split approved by the owner: A — Rize, PARAGON, Qatygez, Vampires of Mars (added 22.11.2026); B — Ressurection, Yosen, Nova, ENCE (NEMRAX removed on 20.11.2026,
Ressurection moved from A to B on 21.11.2026, both at the owner's request; Ressurection and Nova disbanded 22–23.11, Revise joined B 24.11.2026).
S — Flow Genius (added 23.11.2026). W PHX is not in the season. Player tuple: (role, nickname, discord_id, stars or None)."""

SEASON = "Сезон 1"

TEAMS = {
    "S": [
        ("Flow Genius", "🌊", "", "", []),  # 23.11.2026 by the owner; the Discord roster has no captain or players yet
    ],
    "A": [
        ("Rize", "😠", "1448833884073758892", "Исалагаю", [
            ("jungle", "shinsu", "1039145030348185610", None), ("roam", "Chessterr.", "907695449870311494", 401),
            ("mid", "21.", "1289059542063124514", None), ("exp", "Исалагаю", "1448833884073758892", None),
            ("gold", "Cody", "673450528000442378", None)]),
        ("PARAGON", "🌀", "1542865791605809205", "SH1ON", [
            ("jungle", "SH1ON", "1542865791605809205", 219), ("roam", "Nightcrawler Gone", "473777935783034891", None),
            ("mid", "Nightfall", "1381932070112198709", None), ("exp", "-keneziS", "666975261870522379", None),
            ("gold", "T I Ø 4'", "1266029372989767710", 278)]),
        ("Qatygez", "⚔️", "1456353224880685066", "EvosTzyy.", [
            ("jungle", "Kyotaka", "1221182720626004160", 233), ("roam", "Markiz", "1187375557483167866", 278),
            ("mid", "Yvesssy", "712982306712846377", None), ("exp", "Kaki.", "872639853026750494", 151),
            ("gold", "EvosTzyy.", "1456353224880685066", 266)]),
        ("Vampires of Mars", "🧛", "406088908372312068", "Demoria", [
            ("jungle", "ArsseN", "982330517452124241", None), ("roam", "Flash⚡", "643769982479761418", 359),
            ("mid", "Demoria", "406088908372312068", 401), ("exp", "the 8th.", "717766127203385347", 149),
            ("gold", "ковил emperor.", "1413135463891341353", 289), ("sub", "Arcane", "690460696105844758", 357)]),
        # 23.11.2026 by the owner: places held for two teams expected to join league A
        ("Команда 1", "", "", "", []),
        ("Команда 2", "", "", "", []),
    ],
    "B": [
        ("Ressurection", "💀", "1547710491290370069", "Oh!?", [
            ("jungle", "Arcane", "690460696105844758", 210), ("roam", "Yotta", "398787632101851137", 300),
            ("mid", "Seishin`", "662988651550081024", 218), ("exp", "elite of exp.", "1307981654026879017", 118),
            ("gold", "toast", "1570853115953938554", None), ("sub", "Aliss", "237835987936477194", None),
            ("sub", "Oh!?", "1547710491290370069", 127), ("sub", "It’s really Era?", "1034175098535559169", 167)]),
        ("Yosen", "🌒", "1193948194430783519", "adik egoist", [
            ("jungle", "adik egoist", "1193948194430783519", 175), ("roam", "License", "1370467825562681507", 170),
            ("mid", "ɪsᴏ luv ᴄ.", "464068995612540929", 155), ("exp", "ashioka?", "1119667786218733699", 128),
            ("gold", "yellow flash.", "921362201934192720", 124)]),
        ("Nova", "🌟", "1070722742120366220", "safkaaaaa", [
            ("jungle", "zhāng wáy.", "932246846884155472", 120), ("roam", "M", "986231732233728020", None),
            ("mid", "safkaaaaa", "1070722742120366220", 116), ("exp", "Kaen", "1330194293691908267", None),
            ("gold", "ᴀʟᴘɪɴᴀ", "1314943839978520619", 137), ("sub", "sᴀɴᴇᴍɪ`風", "732913232599056504", 159),
            ("sub", "ɢᴜᴀʀᴅ", "1571112846828240918", 209), ("sub", "Eroha7182", "1049699140554211359", None)]),
        ("ENCE", "🦑", "966623409641512990", "ZapIsFaster14", [
            ("jungle", "vbiskee81", "1466326211855913103", 128), ("roam", "ZapIsFaster14", "966623409641512990", 79),
            ("mid", "花吹雪", "675698578500485140", 180), ("exp", "worst33", "1326081079412527145", 113),
            ("gold", "raff checo’11", "393431246337998859", 144), ("sub", "PSiBLADES", "495679652510302218", 121)]),
        ("Revise", "🍀", "1210870907195891762", "Hal is Parallax.", [  # 24.11.2026 by the owner, in place of Nova
            ("jungle", "cкaйлep пpaйм!", "1296925920237719552", 191), ("roam", "Yotta", "398787632101851137", 312),
            ("mid", "аска 139", "1113872393975378052", 135), ("exp", "Hal is Parallax.", "1210870907195891762", 156),
            ("gold", "VeyzØ", "856873907779928065", 372)]),
    ],
}
