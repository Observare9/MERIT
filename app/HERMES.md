# Hermes Harness Link

The direct connection is **off by default**. Manual handoff still works without a gateway. Use the direct link when you want an approved MERIT message to reach a Hermes agent running on your computer or a private server.

## Before enabling

Hermes can have its own paid provider, persistent memory, credentials, tools and permission settings. One approved MERIT request may trigger several operations on that server. Use a dedicated, least-privileged Hermes instance with only the appropriate tools enabled. Disable unattended actions on that instance unless you have explicitly authorized them. Set spending limits with its provider.

MERIT supplies a new conversation ID and a single reviewed message on each call. That message can include references or excerpts selected in MERIT. The new ID separates transcripts. Hermes may still retain data and use its configured long-term memory. For separate trust boundaries, use separate instances and credentials.

## Private setup

1. Follow the [official Hermes API server guide](https://hermesagent.com/docs/user-guide/features/api-server). On the machine hosting Hermes, configure the gateway with `API_SERVER_ENABLED=true`, `API_SERVER_HOST=127.0.0.1`, `API_SERVER_PORT=8642` and the default model alias `hermes-agent`. Set `API_SERVER_KEY` privately to a unique random secret of 32–256 letters, digits, underscores or hyphens. Leave browser CORS disabled. Start or restart the intended gateway and verify its loopback address.
2. For a remote VPS, verify its SSH host key and start a private [OpenSSH local forward](https://man.openbsd.org/ssh#L) from the computer running MERIT. Replace `user@server` with your SSH destination.

   ```sh
   ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8642:127.0.0.1:8642 user@server
   ```

   Keep the tunnel open. Stop if the local port is already in use or the remote host identity is unexpected. MERIT trusts the local listener with the credential. Never expose port 8642 to the public internet. A local Hermes installation needs no tunnel.
3. Launch the MERIT desktop process with `MERIT_HERMES_ENABLE=1` and `MERIT_HERMES_KEY` set to the same secret. Supply these to that process via your secret manager. MERIT removes both settings from its inherited environment at startup and holds the valid key in process memory. The launching process can still retain its own copy. Keep the key out of chat, shell history, shared files and source control. The credential authorizes the gateway and is independent of model provider keys.
4. Choose **Hermes · Harness Link** as a participant. Review the destination and send a harmless test such as “Reply only OK. Do not use tools.” Verify both MERIT's response and the server's activity before sending private material. A visible option only indicates local configuration.

## Stop or recover

If the request times out or is interrupted, check Hermes before trying again. Work may still be running. MERIT makes one POST to `/v1/chat/completions` per approved turn and never follows redirects or retries that call automatically. This link does not configure cron jobs, webhooks, Discord or NATS.

Quit the linked MERIT process before closing the tunnel. Relaunch without those environment variables to disable the connection. Rotate the gateway secret if it was exposed. After rotation, start a new MERIT room to approve the new connection.
