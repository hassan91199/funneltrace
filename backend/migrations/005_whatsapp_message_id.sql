-- The channel's own message id (a WhatsApp "wamid"), so a webhook Meta retries is not stored twice.
ALTER TABLE lead_messages ADD COLUMN external_id text;
CREATE UNIQUE INDEX lead_messages_external_id_idx ON lead_messages (external_id)
    WHERE external_id IS NOT NULL;
