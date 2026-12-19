param($T,$D,$W)
$P="$PWD/.venv/Scripts/python.exe"
$env:H3_TEST_RELEASE=$T
foreach($n in 144,121){
 $ids=Get-Content "docs/reply-fail-20261218/flex/reg$n.txt" |ForEach-Object {if($_ -match '^test\S+ \((scripts\.[^)]+)\)'){$Matches[1]}}
 if($ids.Count -ne $n){throw "bad count $($ids.Count)"}
 & $P -m unittest -v @ids *> "$D/reg$n.txt"
 Get-Content "$D/reg$n.txt" -Tail 6
}
& $P scripts/verify_world_state.py --replay docs/world-state/verified --out "$W/world" *> "$D/world.txt"
Get-Content "$D/world.txt" -Tail 4
& $P scripts/test_stutter_network.py --src "$T" *> "$D/network.txt"
& $P -m unittest -v scripts.test_network_guard scripts.test_network_ranges scripts.test_mic_asr *>> "$D/network.txt"
node scripts/test_network_client_1218.mjs "$T" *>> "$D/network.txt"
node scripts/test_network_resume.mjs "$T" *>> "$D/network.txt"
Get-Content "$D/network.txt" -Tail 10
