# RocketChat integration

## OAuth with Cohiva as IdP

### Add application in Cohiva

 - https://demo.cohiva.ch/o/applications
   -> RocketChat, Confidential, Auth. code, Redirect uris: https://chat.demo.cohiva.ch/_oauth/cohivademo (von RocketChat Admin)

 - RocketChat Admin:
   - URL: https://demo.warmbaechli.ch
   - Pfad des Token: /o/token/       (add trailing slash!)
   - Token gesendet über: Nutzdaten                [default]
   - ID Token gesendet über: Wie "Token Sent Via"  [default]
   - Identitätspfad: /portal/me/
   - Autorisierungspfad: /o/authorize/
   - Bereich: username email realname
   - Param Name für Access token: access_token     [default]
   - ID: Client-ID von Cohiva config oben
   - Geheimer Schlüssel: Client-Secret von Cohiva config oben
   - Anmeldungsart: Redirect
   - Text Button: Mit Musterweg-Konto anmelden
   - Schlüsselfeld: E-Mail
   - Feld für Benutzername: username
   - E-Mail-Feld: email
   - Namensfeld: name


Re-enable login from:
===========================
curl http://localhost:3000/api/v1/login  -d "username=USERNAME&password=PASSWORD"
// get you user-id and auth-token

curl -H "X-Auth-Token: LOGIN-TOKEN"  -H "X-User-Id: SOME-ID" -H "Content-type:application/json"  http://localhost:3000/api/v1/settings/Accounts_ShowFormLogin  -d '{ "value": true }'
===========================


