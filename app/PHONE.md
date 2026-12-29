# MERIT on a phone over Tailscale Serve

Phone access starts off. These instructions describe an optional, temporary session. Opening the desktop app does not enable remote access. Tests use simulated requests on loopback. Live Tailscale and phone compatibility still need a check on your device.

## How it works

Keep the desktop listener private. The browser launcher normally uses port 8766 and the standalone Windows app uses 8768. Check the address in your own session. The phone process opens a second listener on 127.0.0.1 port 8767, uses the same local SQLite database and generates a separate request token. Tailscale Serve terminates HTTPS and forwards tailnet requests to the second listener. Both processes can read saved work. Provider discovery and in-progress status are separate per process.

Every request, including page assets, needs the exact configured machine name and one matching Tailscale-User-Login header. The phone browser needs an ordinary user-owned Tailscale identity. Tagged clients lack the required user header. The service also checks HTTPS origins on writes, JSON content type and the phone session's request token.

**Trust boundary.** A process on the PC can forge loopback headers. Only use this on a trusted single-user PC. Never proxy either listener through another service. Use Tailscale Serve alone. Avoid Funnel, public ports, router forwarding and LAN bindings. The login identifies an account. Other devices signed in as the same user can qualify, so restrict tailnet access to the intended devices and TCP port 443.

## Start an approved session

1. Open MERIT on the PC first. Keep the PC awake and connected. Both PC and phone need Tailscale signed into your private network.
2. Check the PC's full MagicDNS name in Tailscale and your phone's exact Tailscale account login. Example values below are placeholders. Review the tailnet access rules and HTTPS setting. Public certificate transparency records can reveal your machine name and tailnet DNS name. Choose a non-sensitive hostname before obtaining a certificate.
3. Run `tailscale serve status` on the PC. If the machine already serves other content on HTTPS 443, stop here. This setup assumes a dedicated origin. Sharing the origin with other web apps could expose journal data.
4. In a terminal in the MERIT folder, start the restricted listener with your own values.

   ```powershell
   python phone.py --host sample.test-tail.ts.net --login tester@example.com
   ```

   The default database is `data/MERIT.db` beside the app. If you selected another database on desktop, pass the same existing local file with `--db`. Use the fully qualified lowercase machine name without a scheme, path, port or trailing dot. The login comparison is exact.

5. In a separate terminal on the PC, start a foreground Serve session only if you approve making this service available in your tailnet.

   ```powershell
   tailscale serve --https=443 http://127.0.0.1:8767
   ```

   Review any HTTPS permission prompt. Confirm Serve reports the exact HTTPS hostname from step 4 and a root proxy to the local phone listener. If the names or target differ, stop Serve with Ctrl+C and correct the configuration.
6. With Tailscale connected on the phone, open the full HTTPS URL shown by Serve in Safari or another browser. Test with a harmless run and check the PC after refreshing. A direct browser request to the loopback phone listener should fail. If you see access denied, check the account, hostname, Tailscale connection and whether the phone is tagged. Keep all identity checks enabled.

## Access and limits

- The approved account can view project conversations, raw journal notes, model responses and library documents, search them, create runs, add notes, prepare context, use the offline library, review public GitHub projects and submit model requests. Model calls can consume quota or money and share selected content with the provider. Check the destination and prompt before sending.
- The phone listener blocks private transcript archive access, backups, snapshots, restores, connector settings, profile changes, document uploads, renaming, checkpoint promotion, demo setup, server shutdown and unrecognized APIs. Some desktop controls may remain visible. Use the desktop for these tasks.
- No provider credentials are supplied to the browser by the phone bridge. Existing journal content and documents may themselves contain private data. This is a shared project view with no per-run access controls.
- Sessions require an awake PC, working Tailscale connection and both foreground processes. The phone does not wake the PC, run scheduled jobs or synchronize separate database copies.

## Stop and revoke

Stop **Serve first** with Ctrl+C in the Serve terminal, then run `tailscale serve status` and verify the phone target disappeared. If that exact mapping remains, disable only that mapping with `tailscale serve --https=443 http://127.0.0.1:8767 off` and verify again. Avoid a global reset because it affects unrelated services. Stop the phone process with Ctrl+C in its own terminal. Closing the desktop alone leaves these two processes running.

If a device is lost, remove its tailnet access and review the account's signed-in devices. Stopping access prevents new requests. It cannot retract previously displayed data or cancel requests already sent to providers.

## Official references

- [Tailscale Serve and identity headers](https://tailscale.com/docs/features/tailscale-serve)
- [Serve commands, foreground operation and disabling a mapping](https://tailscale.com/docs/reference/tailscale-cli/serve)
- [HTTPS certificates and hostname disclosure](https://tailscale.com/docs/how-to/set-up-https-certificates)
