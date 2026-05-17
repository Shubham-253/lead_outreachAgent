"""
Email Reader Tool — connects via IMAP to read unread emails.
Configured for Hostinger Professional Email (or any standard IMAP provider).
"""
import imaplib
import email
import logging
from email.header import decode_header

logger = logging.getLogger(__name__)

class IMAPReader:
    def __init__(
        self,
        imap_server: str,
        imap_port: int,
        imap_username: str,
        imap_password: str,
    ):
        self.imap_server = imap_server
        self.imap_port = imap_port
        self.imap_username = imap_username
        self.imap_password = imap_password

    def list_unread_replies(self, max_results: int = 50) -> list:
        """
        Connect to IMAP, fetch unread emails from the INBOX, and return them as a list of dictionaries.
        """
        if not self.imap_password:
            logger.warning("IMAP password not configured. Cannot read replies.")
            return []

        try:
            # Connect to IMAP server
            mail = imaplib.IMAP4_SSL(self.imap_server, self.imap_port)
            mail.login(self.imap_username, self.imap_password)
            mail.select("INBOX")

            # Search for unread emails
            status, messages = mail.search(None, "UNSEEN")
            if status != "OK":
                logger.error(f"Failed to search IMAP: {status}")
                return []

            email_ids = messages[0].split()
            if not email_ids:
                return []

            # Limit results
            email_ids = email_ids[-max_results:]
            
            emails = []
            for e_id in email_ids:
                # Fetch RFC822 message
                res, msg_data = mail.fetch(e_id, "(RFC822)")
                if res != "OK":
                    continue
                    
                for response_part in msg_data:
                    if isinstance(response_part, tuple):
                        msg = email.message_from_bytes(response_part[1])
                        
                        # Decode subject
                        subject, encoding = decode_header(msg.get("Subject", ""))[0]
                        if isinstance(subject, bytes):
                            subject = subject.decode(encoding if encoding else "utf-8", errors="ignore")
                            
                        # Decode From
                        sender = msg.get("From", "")
                        
                        # Get Date
                        date = msg.get("Date", "")
                        
                        # Get Body
                        body = self._extract_body(msg)
                        
                        # Get In-Reply-To or Message-ID to track thread (if needed)
                        thread_id = msg.get("In-Reply-To") or msg.get("Message-ID", "")
                        
                        emails.append({
                            "id": e_id.decode("utf-8"),  # IMAP sequence ID
                            "thread_id": thread_id,
                            "from": sender,
                            "subject": subject,
                            "date": date,
                            "body": body,
                        })
            
            mail.close()
            mail.logout()
            return emails

        except Exception as e:
            logger.error(f"IMAP read failed: {e}")
            return []

    def mark_as_read(self, message_id: str):
        """
        Mark a specific email as read using its IMAP sequence ID.
        """
        if not self.imap_password:
            return

        try:
            mail = imaplib.IMAP4_SSL(self.imap_server, self.imap_port)
            mail.login(self.imap_username, self.imap_password)
            mail.select("INBOX")
            
            # Store the \Seen flag
            mail.store(message_id, '+FLAGS', '\\Seen')
            
            mail.close()
            mail.logout()
        except Exception as e:
            logger.error(f"Failed to mark IMAP message {message_id} as read: {e}")

    def _extract_body(self, msg) -> str:
        """
        Extract plain text body from the email message.
        """
        if msg.is_multipart():
            for part in msg.walk():
                content_type = part.get_content_type()
                content_disposition = str(part.get("Content-Disposition"))
                
                # Get plain text body
                if content_type == "text/plain" and "attachment" not in content_disposition:
                    try:
                        return part.get_payload(decode=True).decode("utf-8", errors="ignore")
                    except Exception:
                        pass
        else:
            # Not multipart
            content_type = msg.get_content_type()
            if content_type == "text/plain" or content_type == "text/html":
                try:
                    return msg.get_payload(decode=True).decode("utf-8", errors="ignore")
                except Exception:
                    pass
        return ""
