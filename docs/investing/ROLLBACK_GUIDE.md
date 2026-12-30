# Investing Power Rollback Guide

## Current changes

This work added application configuration support and a pure calculation
package. It did not apply database migrations or change database contents.

## Rollback

1. Stop before deploying or starting services against production.
2. Review the intended feature-branch commit and use a new revert commit:
   `git revert <verified-commit>`.
3. Push the revert to the same authorized development branch after review.
4. Do not use `git reset --hard`, `git clean`, force push, or delete database
   volumes.
5. If the updated production Compose file has been adopted by an operator,
   restore configuration only through the operator's approved deployment
   process and provision valid secrets. The previous embedded credentials must
   not be reintroduced.

No schema rollback is needed for the current changes because no migration was
created or applied. A future database change must first follow the backup and
disposable-restore procedure before it is considered for local application.
