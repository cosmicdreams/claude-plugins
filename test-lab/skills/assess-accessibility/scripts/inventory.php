<?php

/**
 * Emits candidate Drupal pages. Run read-only through DDEV and Drush.
 */

use Drupal\Core\Session\AnonymousUserSession;

$anonymous = new AnonymousUserSession();
$switcher = \Drupal::service('account_switcher');
$switcher->switchTo($anonymous);

try {
  $candidates = [];
  $storage = \Drupal::entityTypeManager()->getStorage('node');
  $ids = $storage->getQuery()->accessCheck(TRUE)->condition('status', 1)->execute();
  $rabbit = \Drupal::hasService('rabbit_hole.behavior_invoker')
    ? \Drupal::service('rabbit_hole.behavior_invoker') : NULL;

  foreach (array_chunk($ids, 100) as $batch) {
    foreach ($storage->loadMultiple($batch) as $node) {
      if (!$node->access('view', $anonymous)) {
        continue;
      }
      $behavior = $rabbit ? $rabbit->getBehaviorPlugin($node) : NULL;
      if ($behavior && $behavior->getPluginId() !== 'display_page') {
        continue;
      }
      $candidates[] = ['path' => $node->toUrl()->toString(), 'source' => 'node:' . $node->bundle()];
    }
    $storage->resetCache($batch);
  }

  $access = \Drupal::service('access_manager');
  foreach (\Drupal::service('router.route_provider')->getAllRoutes() as $name => $route) {
    $path = $route->getPath();
    $methods = $route->getMethods();
    // Exclude routes for administration, machine consumers and state changes.
    if (str_starts_with($name, '<') ||
        preg_match('/(?:^|[._])(?:user|saml|oidc|openid|oauth|ajax|callback|add|delete|edit|update|submit|token)(?:[._]|$)/i', $name) ||
        str_contains($path, '{') || ($methods && !in_array('GET', $methods)) ||
        $route->getOption('_admin_route') || $route->getRequirement('_csrf_token') ||
        $route->getRequirement('_csrf_request_header_token') || $route->getDefault('_format') ||
        $route->getDefault('_entity_form') ||
        preg_match('#^/(?:admin|user|batch|system|devel|cron|update|contextual|editor|filter|jsonapi|rest|session|sites|core|_)#', $path)) {
      continue;
    }
    if (!$access->checkNamedRoute($name, [], $anonymous)) {
      continue;
    }
    $source = str_starts_with($name, 'view.') ? 'view:' . explode('.', $name)[1] : 'route:' . $name;
    $candidates[] = ['path' => $path, 'source' => $source];
  }
  echo json_encode($candidates, JSON_THROW_ON_ERROR | JSON_INVALID_UTF8_SUBSTITUTE);
}
finally {
  $switcher->switchBack();
}
