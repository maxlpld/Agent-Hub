"""SPM Studio built-in projects of beta.7, used as regression data (the SPM host adapter ships them)."""
SPM_PROJECTS = [
    {'id': 'scripts', 'name': 'Scripts & analysis tools', 'folder': 'scripts',
     'keywords': ['script', 'tool', 'module', 'analysis tool', 'module.json', 'module.py', 'fit', 'lattice',
                  'herringbone', 'molecule', 'fft', 'spectroscopy', 'python', 'plot', 'histogram', 'outil',
                  'analyse', 'ajuster'],
     'instructions': 'Analysis tools of SPM Studio (scripts folder). Read the folder guide before creating or '
                     'changing a tool, validate it, and say where it appears in the Tools list.'},
    {'id': 'personalisation', 'name': 'Personalisation', 'folder': 'customization',
     'keywords': ['theme', 'colour', 'color', 'colormap', 'profile', 'export preset', 'export profile',
                  'shortcut', 'font', 'plot style', 'customization', 'customisation', 'thème', 'couleur',
                  'raccourci', 'profil', 'police', 'personnalis'],
     'instructions': 'SPM Studio customization files (themes, colormaps, profiles, export presets, plot styles, '
                     'shortcuts). Read the README.md of the folder first; keep every file importable.'},
    {'id': 'documents', 'name': 'LaTeX & presentations', 'folder': 'documents',
     'keywords': ['latex', 'overleaf', 'slide', 'presentation', 'beamer', 'tex', 'paper', 'article', 'poster',
                  'figure caption', 'diapo', 'présentation'],
     'instructions': 'LaTeX projects and presentations of SPM Studio. Use the editor requests or edit the '
                     'project files directly; the editors reload changed files.'},
    {'id': 'app', 'name': 'SPM Studio app (patches & releases)', 'folder': 'app',
     'keywords': ['patch', 'bug', 'crash', 'feature', 'release', 'github', 'commit', 'pull request', 'push',
                  'version', 'source code', 'main_window', 'settings dialog', 'interface', 'gui', 'button',
                  'correctif', 'fonctionnalité'],
     'instructions': 'Changes to SPM Studio itself. Back up each edited file (name.bak), keep changes minimal, '
                     'check with py_compile, and say when a restart is needed. Releases go through GitHub.'},
    {'id': 'everyday', 'name': 'Everyday & admin', 'folder': 'general',
     'keywords': ['email', 'e-mail', 'mail', 'reply to', 'letter', 'form', 'invoice', 'appointment', 'bank',
                  'insurance', 'tax', 'administrative', 'translate', 'courrier', 'répondre', 'lettre',
                  'facture', 'impôt', 'administratif', 'rendez-vous', 'traduire', 'assurance'],
     'instructions': 'Everyday tasks: e-mails, letters, forms, administrative questions, translations. Write '
                     'drafts the user can copy; never send anything on the user\'s behalf without asking.'},
]
