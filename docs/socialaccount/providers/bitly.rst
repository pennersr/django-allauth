Bitly
-----

.. warning::

    Bitly's API provides no separate user ID, so allauth must use the
    username (``login``). If Bitly reassigns it, the new owner could sign in
    to the previous owner's linked local account.
