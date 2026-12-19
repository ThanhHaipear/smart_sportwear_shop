SET ROLE chatbot_owner;

ALTER TABLE chatbot.chat_sessions
    ADD COLUMN IF NOT EXISTS shopping_context jsonb,
    ADD COLUMN IF NOT EXISTS shopping_context_started_at timestamptz;

RESET ROLE;
