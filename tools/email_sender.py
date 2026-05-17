"""
Email Sender Tool — sends emails via standard SMTP.
Configured for Hostinger Professional Email (or any standard SMTP provider).
"""
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import logging

logger = logging.getLogger(__name__)


class SMTPSender:
    def __init__(
        self,
        smtp_server: str,
        smtp_port: int,
        smtp_username: str,
        smtp_password: str,
    ):
        self.smtp_server = smtp_server
        self.smtp_port = smtp_port
        self.smtp_username = smtp_username
        self.smtp_password = smtp_password

    def send_email(
        self,
        to: str,
        subject: str,
        body: str,
        sender_name: str,
        sender_email: str,
        reply_to: str = None,
    ) -> dict:
        """
        Send an email using SMTP.
        Returns a dict containing the message ID (we use the Message-ID header if needed, but for SMTP we just return success).
        """
        if not self.smtp_password:
            raise ValueError(
                "SMTP password is not configured. Please add SMTP_PASSWORD to your .env file."
            )

        msg = MIMEMultipart("alternative")
        msg["To"] = to
        msg["Subject"] = subject

        from_header = f"{sender_name} <{sender_email}>" if sender_name else sender_email
        msg["From"] = from_header

        if reply_to:
            msg["Reply-To"] = reply_to

        # Add both plain text and HTML versions
        plain_text = body
        html_body = body.replace("\n", "<br>")
        html = f"""
        <html><body style="font-family: Arial, sans-serif; font-size: 15px; color: #222; line-height: 1.6;">
        {html_body}
        </body></html>
        """

        msg.attach(MIMEText(plain_text, "plain"))
        msg.attach(MIMEText(html, "html"))

        # Connect and send via SMTP over SSL
        try:
            if self.smtp_port == 465:
                server = smtplib.SMTP_SSL(self.smtp_server, self.smtp_port)
            else:
                server = smtplib.SMTP(self.smtp_server, self.smtp_port)
                server.starttls()
            
            server.login(self.smtp_username, self.smtp_password)
            server.send_message(msg, from_addr=self.smtp_username)
            server.quit()
            
            # Since SMTP doesn't return a Google-style ID, we just return a placeholder or generate one
            import uuid
            msg_id = str(uuid.uuid4())
            return {"id": msg_id, "status": "sent"}
            
        except Exception as e:
            logger.error(f"SMTP send failed to {to}: {e}")
            raise

