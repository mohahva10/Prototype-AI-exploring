ALTER TABLE meeting_assistant.meetings ADD COLUMN browser_owner text;

CREATE INDEX meetings_browser_owner_id
    ON meeting_assistant.meetings (browser_owner, id DESC);

ALTER POLICY meeting_app_access ON meeting_assistant.meetings
    USING (browser_owner = nullif(current_setting('app.browser_owner', true), ''))
    WITH CHECK (browser_owner = nullif(current_setting('app.browser_owner', true), ''));

CREATE TABLE meeting_assistant.gemini_daily_usage (
    day date PRIMARY KEY,
    uses integer NOT NULL CHECK (uses > 0)
);

REVOKE ALL ON TABLE meeting_assistant.gemini_daily_usage FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON meeting_assistant.gemini_daily_usage TO meeting_app;
ALTER TABLE meeting_assistant.gemini_daily_usage ENABLE ROW LEVEL SECURITY;
CREATE POLICY gemini_app_access ON meeting_assistant.gemini_daily_usage
    FOR ALL TO meeting_app USING (true) WITH CHECK (true);
