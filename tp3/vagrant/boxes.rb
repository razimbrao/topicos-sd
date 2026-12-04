# Boxes Vagrant do TP3, usadas por vagrant/Vagrantfile e box/Vagrantfile.
#
# As boxes ficam versionadas em partes de 90 MB (tp2/box/parts e tp3/box/parts).
# box_url remonta o .box a partir das partes e confere o SHA-256, so quando a box
# ainda nao esta registrada no Vagrant desta maquina.
TP3_DIR = File.expand_path("..", __dir__) unless defined?(TP3_DIR)

require "digest"
require "fileutils"

VAGRANT_HOME = ENV["VAGRANT_HOME"] || File.join(Dir.home, ".vagrant.d")

def box_spec(dir, prefix)
  version = File.read(File.join(dir, "VERSION")).strip
  { dir: dir, name: "dcc091a-#{prefix}-jammy-#{version}", file: "#{prefix}-jammy-#{version}.box" }
end

def box_registered?(box)
  Dir.exist?(File.join(VAGRANT_HOME, "boxes", box[:name]))
end

def box_parts(box)
  Dir.glob(File.join(box[:dir], "parts", "#{box[:file]}.[0-9][0-9][0-9]")).sort
end

# Remonta o .box a partir das partes so se a box ainda nao estiver registrada
# no Vagrant desta maquina (mesma logica do tp2/Vagrantfile).
def box_url(box)
  return nil if box_registered?(box)

  parts = box_parts(box)
  if parts.empty?
    warn "AVISO: partes da box nao encontradas em #{box[:dir]}/parts "          "(se o checkout as excluiu: git sparse-checkout disable)"
    return nil
  end
  out = File.join(__dir__, ".vagrant", "box", box[:file])
  expected = File.read(File.join(box[:dir], "parts", "#{box[:file]}.sha256")).strip
  unless File.exist?(out) && Digest::SHA256.file(out).hexdigest == expected
    FileUtils.mkdir_p(File.dirname(out))
    puts "==> Montando #{box[:file]} a partir de #{parts.size} partes..."
    File.open(out, "wb") { |f| parts.each { |p| File.open(p, "rb") { |src| IO.copy_stream(src, f) } } }
    unless Digest::SHA256.file(out).hexdigest == expected
      File.delete(out)
      warn "AVISO: checksum da box nao confere"
      return nil
    end
  end
  "file:///" + File.expand_path(out).sub(%r{\A/}, "")
end

TP3_BOX = box_spec(File.join(TP3_DIR, "box"), "tp3")
TP2_BOX = box_spec(File.join(TP3_DIR, "..", "tp2", "box"), "tp2")
