Drip
--------

.. warning::

    Drip's API provides no stable user ID, so allauth must use the email
    address. If Drip reassigns it, the new owner could sign in to the
    previous owner's linked local account.

App registration (get your key and secret here)
    https://www.getdrip.com/user/applications

Authentication documentation
    https://developer.drip.com/?shell#oauth

Development callback URL
    https://localhost:8000/accounts/drip/login/callback/

Make sure the registered application is active.
