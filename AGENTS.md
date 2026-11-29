# Independent testing

After changes that require restarting a running app or server to take effect,
explicitly remind the user to restart it before independent testing. Include
any required browser refresh or new-game step, since existing in-memory games
and saved games retain their previous state. State these steps in the final
handoff when applicable; do not assume the running process reloads changes.

Do not restart a server automatically if doing so would discard active games
without the user's authorization.
