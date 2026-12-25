# Working rules

Keep changes minimal.

## Coordination

Several agents share this project. Use session-bound `cops`. Before work and before each shared edit check `170`
then `mail-work`. Start with `mail-work --task 'summary'` and finish with `mail-work --clear`.

`171 ID` reads a message, `172 ID BODY` replies and `173 TO SUBJECT BODY` sends one. Reserve shared files with
`175 PATH... --reason TEXT` before editing them and release them with `176 ID...`. Settle conflicts with the owner.
