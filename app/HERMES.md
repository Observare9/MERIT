# Sending a message to Hermes

You can review a message and paste it into Hermes yourself. That works without a gateway. To send it directly from MERIT to a Hermes instance on your computer or private server, use **Harness Link**. The connection starts off.

## Before you connect

MERIT sends one reviewed message under a fresh conversation ID. Read the selected excerpts and references too. They're part of that message. A new ID keeps the transcripts separate, but Hermes can retain data in long-term memory.

One message can start several operations on the other machine. Use a dedicated instance, enable only the tools it needs and set spending limits with its provider. Leave unattended actions disabled unless you've approved them. If two projects must stay apart, use separate instances and credentials.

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
