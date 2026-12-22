"""Compare GitHub release tags without discarding prerelease suffixes."""
import logging


def get_latest(target, check, full_data=False, online=True):
    import requests
    from packaging.version import InvalidVersion, Version
    from octoprint.plugins.softwareupdate.exceptions import NetworkError
    from octoprint.plugins.softwareupdate.version_checks import (
        check_github_apiresponse, check_github_ratelimit,
    )

    current = check['current']
    info = {'local': {'name': current, 'value': current},
            'remote': {'name': '?', 'value': '?', 'release_notes': None},
            'needs_online': True}
    if not online:
        return info, True

    url = 'https://api.github.com/repos/{}/{}/releases'.format(check['user'], check['repo'])
    releases = []
    while url:
        try:
            response = requests.get(url, params={'per_page': 100}, timeout=(3.05, 30))
        except requests.RequestException as exc:
            raise NetworkError(cause=exc) from exc
        logger = logging.getLogger(__name__)
        check_github_ratelimit(logger, response)
        check_github_apiresponse(logger, response)
        for release in response.json():
            if release.get('draft') or (release.get('prerelease') and not check.get('prerelease')):
                continue
            try:
                version = Version(release['tag_name'])
            except (KeyError, TypeError, InvalidVersion):
                continue
            releases.append((version, release))
        url = response.links.get('next', {}).get('url')

    if not releases:
        info['remote'] = {'name': '-', 'value': None, 'release_notes': None}
        return info, True
    version, release = max(releases, key=lambda item: item[0])
    info['remote'] = {'name': release.get('name') or release['tag_name'],
                      'value': release['tag_name'], 'release_notes': release.get('html_url')}
    return info, Version(current) >= version
