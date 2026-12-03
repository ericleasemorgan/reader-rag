<xsl:stylesheet xmlns:xsl="http://www.w3.org/1999/XSL/Transform" version="1.0">

  <!-- add-id.xsl - enhance each sentence (s) element with an identifier  -->
  
  <!-- Eric Lease Morgan (eric_morgan@infomotions.com)                    -->
  <!-- (c) Infomotions, LLC; distributed under a GNU Public License       -->
  
  <!-- December 3, 2026 - first documentation but written a long time ago -->

  <xsl:output method="xml" omit-xml-declaration="yes"/>

  <xsl:template match="s">
    <xsl:copy>
      <xsl:attribute name="xml:id">
        <xsl:value-of select="generate-id(.)"/>
      </xsl:attribute>
      <xsl:apply-templates select="@*|node()"/>
    </xsl:copy>
  </xsl:template>

  <xsl:template match="@*|node()">
    <xsl:copy>
      <xsl:apply-templates select="@*|node()"/>
    </xsl:copy>
  </xsl:template>

</xsl:stylesheet>
