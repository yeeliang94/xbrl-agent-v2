# Request to IT: single sign-on for XBRL Agent

Fill in the two parts in brackets before sending. With no live address yet, leave out the live line and ask for
the test registration first. The plan behind it is `docs/go-live-plan.md`, C4.

---

**Subject: Single sign-on for XBRL Agent**

Hi,

We would like staff to sign in to XBRL Agent, an internal web app, with their firm account. The app will use
OpenID Connect (authorization code flow with PKCE). Please could you answer the questions and register the app.

**Questions**

1. Which sign-in service should the app use: Google, Microsoft, or the firm's own identity service?
2. Does it support OpenID Connect, or only SAML?
3. If OpenID Connect, what is its discovery address (it ends in `/.well-known/openid-configuration`), and what
   exact issuer do its tokens name?
4. What does it send about a person: email, name and a permanent ID? Is the email marked as verified? Which
   field proves that it is a staff account and not a personal or guest one?
5. Which email domains do our staff use? Is an email address ever given to a new person after someone leaves?
6. Can access be limited to a named group of staff?
7. When someone leaves, how soon does their sign-in stop?
8. Does it support `prompt=select_account`, so that a shared computer asks which account to use?
9. Is there a test set-up we can use before the live one?
10. Does the app need a security review or approval first? How long does that take?
11. Can a server on Azure reach the sign-in service, or does it need a network rule?

**Please register**

Two separate registrations, so the live one never accepts a test address.

- Names: XBRL Agent, and XBRL Agent test
- Type: web application with a client secret, one secret for each
- Access asked for: `openid`, `email` and `profile` only. The app does not read mail, files or calendars.
- Reply: sent back to the return address as a `GET` with a query (`response_mode=query`), not a form post
- Return address, live: `https://[live site address]/api/auth/sso/callback`
- Return address, test: `http://localhost:8100/api/auth/sso/callback`
- Contact: [name of the app's owner]

**Please send back**

- The client ID for each registration, and the discovery address.
- Each client secret, through the firm's approved way of sharing secrets, not by email or chat.
- The date each secret expires, and who renews it.

Thank you.
