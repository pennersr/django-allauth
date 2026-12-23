Security
========

This section highlights security considerations for regular accounts and
explains how your configuration affects the protections django-allauth provides.

.. _account-pre-hijacking:

Account Pre-Hijacking
*********************

django-allauth helps protect against *account pre-hijacking*, where someone
signs up using another person's email address and retains access after the
owner starts using the account.

With mandatory email verification, the person who started the signup cannot
log in until the address is verified. They may have set a password or
linked a social account during signup. If nobody has logged in yet,
django-allauth also protects the email owner in two ways:

* **Passwordless login by code.** If the owner logs in with a code sent to
  the unverified email address, django-allauth disables the existing password
  and disconnects social accounts.
* **Password reset.** If the owner resets the password with a code sent to
  the unverified address, django-allauth disconnects social accounts and
  keeps the new password. A reset link identifies only the account, so
  django-allauth disconnects social accounts only if none of the email
  addresses are verified.

Two configurations limit these protections. Even then, the email owner
may notice the signup before ever visiting the site. For example, with
optional email verification, django-allauth still sends a confirmation
email. Receiving one without having signed up is an early indication that
someone else has used their address.


Optional Email Verification
---------------------------

With ``ACCOUNT_EMAIL_VERIFICATION`` set to ``"optional"`` (the default) or
``"none"``, someone can log in and connect a social account before verifying
their email address. Once someone has logged in, django-allauth preserves
connected social accounts during password resets and logins by code. If
the email owner later signs in by code or through social email
authentication, both people may have access to the account.

If you rely on email ownership to establish a user's identity, we strongly
recommend setting :ref:`ACCOUNT_EMAIL_VERIFICATION <account-email-verification>`
to ``"mandatory"`` and including ``"email*"`` in ``ACCOUNT_SIGNUP_FIELDS``.


.. _account-email-and-phone:

Combining Email and Phone Login
-------------------------------

If both ``"email"`` and ``"phone"`` are present in ``ACCOUNT_SIGNUP_FIELDS``,
two different people can verify the email address and phone number on the
same account. This is possible even if both fields are required (``"email*"``
and ``"phone*"``) and verification is mandatory. If your site allows
passwordless login by both email and SMS, each person may then be able
to log in to the account.

For example, someone can sign up with their own phone number and another
person's email address. They verify the phone number but cannot complete
email verification. The email owner later logs in with an emailed code or
resets the password and verifies the address. The original phone number
remains on the account and can still receive SMS login codes.

The same applies in reverse if the person who started the signup controls
the email address and the phone owner later logs in by SMS. Neither login
by code nor password reset removes the other contact method.


Removing Abandoned Signups
--------------------------

Periodically removing abandoned signups can limit the time available for
account pre-hijacking. A user may have verified their email address without
ever logging in. When deciding which accounts to remove, consider how long
verification links and codes remain valid and what application data would
be deleted along with each account.


Account Enumeration
*******************

The signup and password reset forms can reveal whether an email address
has an account. Leave ``ACCOUNT_PREVENT_ENUMERATION`` enabled to limit this
disclosure. With optional or disabled email verification, the default
setting gives email uniqueness priority over hiding existing accounts.
See :doc:`configuration` for the trade-offs of using ``"strict"`` and
allowing address changes during verification.


Rate Limits
***********

Review the :doc:`account rate limits <rate_limits>` for login attempts,
verification codes and password resets. They depend on a working cache and
accurate client IP addresses. Check the :doc:`deployment requirements
<../common/rate_limits>`, particularly if your site runs behind a proxy.
The :doc:`Django admin login <../common/admin>` uses a separate login view
by default and is not covered by these limits.


Account Changes
***************

Set ``ACCOUNT_REAUTHENTICATION_REQUIRED`` to ``True`` to require recent
authentication before sensitive account changes. The default
``ACCOUNT_REAUTHENTICATION_TIMEOUT`` is five minutes. Enable
``ACCOUNT_EMAIL_NOTIFICATIONS`` to notify users of changes such as a
password reset.
