# ctl — the control channel

The box publishes itself and then pulls orders. No inbound port, no tunnel,
no `/dev/net/tun`.

```
ctl/cmd.txt   what to run      (PowerShell, plain text)
ctl/out.txt   what came back   (stdout+stderr, truncated to ~180 KB)
ctl/hello.txt agent heartbeat, written at boot
```

## Protocol

`cmd.txt` must carry an id header. The agent skips anything whose id it has
already run, so a boot loop never replays the last order.

```
# id: a7f3c1          <- new id = new run
Get-Date
```

Bump the id on every order. Anything without a `# id:` line is ignored.

Latency is ~10 s poll + execution. State (`$lastAck`) lives in the agent's
memory, so a fresh box re-runs the last id once — harmless, and it means a
rotation self-heals.

## Queueing an order from here

```bash
cd /tmp/opencode/rdp
NEWID=$(uuidgen | cut -c1-8)
printf '# id: %s\n%s\n' "$NEWID" 'Get-Date; whoami' > ctl/cmd.txt
git add ctl/cmd.txt && git commit -qm "ctl: $NEWID" && git push -q

# watch for the reply
for i in $(seq 1 40); do
  sleep 10
  if grep -q "$NEWID" <(curl -s "https://raw.githubusercontent.com/slimekrew/rdp/main/ctl/out.txt?x=$RANDOM"); then
    curl -s "https://raw.githubusercontent.com/slimekrew/rdp/main/ctl/out.txt?x=$RANDOM"
    break
  fi
done
```

## Recipes that matter on this box

Screenshot the desktop (session 0 capture, works headless):

```powershell
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$b = New-Object Drawing.Bitmap ([Windows.Forms.SystemInformation]::VirtualScreen.Width), ([Windows.Forms.SystemInformation]::VirtualScreen.Height)
[Drawing.Graphics]::FromImage($b).CopyFromScreen(0,0,0,0,$b.Size)
$b.Save("$env:RUNNER_TEMP\shot.png")
$b64 = [Convert]::ToBase64String([IO.File]::ReadAllBytes("$env:RUNNER_TEMP\shot.png"))
$h = @{ Authorization = "Bearer $env:GH_TOKEN"; 'User-Agent' = 'rdp-agent' }
$body = @{ message = 'shot'; content = $b64; branch = 'main' } | ConvertTo-Json
Invoke-RestMethod -Uri "https://api.github.com/repos/$env:REPO/contents/shots/shot.png" -Method Put -Headers $h -Body $body -ContentType 'application/json' | Out-Null
Write-Output 'shot pushed'
```

Synthetic input into the interactive session needs a scheduled task in session 1
(`schtasks /create /tn x /tr ... /sc once /st 00:00 /ru runneradmin /it`), not a
direct `SendKeys` from the agent — the agent runs in the service context.

## Limits, plainly

- commands run as `runneradmin`, no elevation beyond what the runner already has
- the box dies at 6h (this job) or on cancellation; nothing on its disk survives
- GitHub sees every order and every reply — it's a public repo, treat it as such
