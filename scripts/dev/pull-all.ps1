$repo = "$PSScriptRoot/../.."
git -C $repo fetch origin --prune
if ($LASTEXITCODE) { exit 1 }

$current = git -C $repo branch --show-current
$branches = git -C $repo for-each-ref --format="%(refname:strip=3)" refs/remotes/origin/
foreach ($branch in $branches) {
    if ($branch -eq 'HEAD') { continue }
    if ($branch -ceq $current) {
        git -C $repo merge --ff-only "origin/$branch"
    } else {
        git -C $repo fetch --no-tags . "refs/remotes/origin/${branch}:refs/heads/$branch"
    }
}
