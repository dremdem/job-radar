"""What happened with a company: applications, rejections, mail and answers.

``rejections`` flags the vacancies of a company that said no, ``applications``
rebuilds past applications from confirmation mail and ``contacts`` merges mail,
applications, rejections, notes and events into one company history. ``sent`` lists the
applications you sent, from mail and from the queue, each once; ``answers`` says what a
company answered to them. See docs/applications.md.

Usage:
    import job_radar.history as history
"""
