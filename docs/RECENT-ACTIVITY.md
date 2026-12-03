# Validating Recently Played on Discord

Use a disposable graphical session with a test account and a real game. Check
that activity sharing and the game's visibility are enabled, and that the
account can display Recently Played. Record the client version, game, launch
method (native or Proton), and the current last-played time or duration.

1. Play with the detector stopped. Check whether Discord lists the running
   game in Registered Games. After closing it, record the profile result.
2. Repeat with the detector enabled and `use_game_pid` set to `false` for
   that game. Restart the detector after changing this option.
3. Repeat with `use_game_pid` set to `true`. Keep the account, client,
   application ID, play duration and delay before checking the profile the same.

For each run record the start and stop times, live presence and any change
in last-played time or duration after closing. For detector runs also record
the PID and client ID from `--scan` during play. An existing tile alone cannot
identify which run Discord recorded. Repeat the comparison separately on the
official Linux client and Vesktop. A fake IPC server can verify the published
payload and its cleanup. Profile persistence requires observation on Discord.
