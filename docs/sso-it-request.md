# Request to IT: single sign-on for XBRL Agent

Ready to send. Fill in the two parts in brackets first. The plan behind it is `docs/go-live-plan.md`, C4.

---

**Subject: Single sign-on for XBRL Agent**

Hi,

We would like staff to sign in to XBRL Agent, an internal web app, with their firm account. The app will use
OpenID Connect (authorization code flow with PKCE). Please could you answer the questions and register the app.

**Questions**

1. Which sign-in service should the app use: Google, Microsoft, or the firm's own identity service?
2. Does it support OpenID Connect? If so, what is its discovery address (it ends in
   `/.well-known/openid-configuration`)?
3. Does it send a person's email, name and a permanent ID? Is the email marked as verified?
4. Which email domains do our staff use?
5. Can access be limited to a named group of staff?
6. Is there a test set-up we can use before the live one?
7. Does the app need a security review or approval first? How long does that take?
8. Can a server on Azure reach the sign-in service, or does it need a network rule?

**Please register**

- Name: XBRL Agent
- Type: web application with a client secret
- Access asked for: `openid`, `email` and `profile` only. The app does not read mail, files or calendars.
- Return address, live: `https://[live site address]/api/auth/sso/callback`
- Return address, test: `http://localhost:8100/api/auth/sso/callback`
- Contact: [name of the app's owner]

**Please send back**

- The client ID and the discovery address.
- The client secret, through the firm's approved way of sharing secrets, not by email or chat.
- The date the secret expires, and who renews it.

Thank you.
